"""Gradio demo — three tabs.

**Compare engines** is the benchmark one: drop a page, tick the engines that are ready,
and see what each actually returns side by side, with how long it took. It's the fastest
way to understand *why* one engine outscores another — the leaderboard tells you a table
was missed, this shows you what came back instead.

The **PDF** tab shows the per-page routing table, so you can watch pdf-inspector take the
pages with a text layer for free while only the rest go to the GPU. **Image modes** is
DeepSeek-OCR's four raw prompt modes.
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

import gradio as gr

from . import backends
from .client import OcrClient
from .config import settings
from .grounding import parse_grounding, strip_grounding
from .modes import MODES
from .pdf import classify
from .pdf2md import NATIVE, OCR, convert
from .render import draw_regions

_CHOICES = [(f"{m.name} — {m.help.split('.')[0]}", m.name) for m in MODES.values()]

_SOURCE_LABEL = {
    NATIVE: "✅ text layer (local)",
    OCR: "🖼 OCR (GPU)",
    "missing": "⚠️ not read",
    "failed": "❌ OCR failed",
}


# ------------------------------------------------------------------ PDF tab


def _inspect(pdf_file) -> str:
    """Classify without extracting — the cheap 'what am I dealing with' answer."""
    if not pdf_file:
        return "Upload a PDF first."
    try:
        i = classify(pdf_file)
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        return f"❌ {e}"

    rows = [
        f"**{i.pdf_type}** · {i.confidence:.0%} confidence · {i.page_count} page(s) · detected in {i.detect_ms} ms",
    ]
    if i.pages_needing_ocr:
        rows.append(
            f"{len(i.pages_needing_ocr)} of {i.page_count} page(s) have no text layer "
            f"→ page(s) {list(i.pages_needing_ocr)} would go to DeepSeek-OCR-2."
        )
    else:
        rows.append("Every page has a text layer — this converts locally, with no GPU.")
    if i.pages_with_tables:
        rows.append(f"Tables detected on page(s) {list(i.pages_with_tables)}.")
    if i.has_encoding_issues:
        rows.append("⚠️ The text layer has encoding issues — try **ocr** to bypass it.")
    return "\n\n".join(rows)


def _convert(pdf_file, strategy: str, select_pages: str, dpi: int, page_markers: bool):
    """Run pdf2md; return (markdown, routing table, download file, overlay gallery)."""
    if not pdf_file:
        return "", "Upload a PDF first.", None, []

    overlay_dir = Path(tempfile.mkdtemp(prefix="pdf2md-overlays-"))
    try:
        result = convert(
            pdf_file,
            strategy=strategy,
            select_pages=select_pages.strip() or None,
            dpi=int(dpi),
            overlay_dir=overlay_dir,
        )
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        return "", f"❌ {e}", None, []

    md = result.to_markdown(page_markers=page_markers)

    table = ["| Page | Read by | Time |", "|---|---|---|"]
    for p in result.pages:
        detail = f" — {', '.join(p.reasons)}" if p.reasons and p.source != NATIVE else ""
        table.append(f"| {p.page} | {_SOURCE_LABEL.get(p.source, p.source)}{detail} | {p.ms or 0} ms |")

    i = result.info
    status = [
        f"**{i.pdf_type}** · {i.page_count} page(s) · strategy `{result.strategy}` · "
        f"{result.elapsed_ms} ms total (detect {i.detect_ms} ms)",
        f"{len(result.native_page_numbers)} page(s) read locally, "
        f"{len(result.ocr_pages)} sent to the GPU.",
        "\n".join(table),
    ]
    if result.failed_pages:
        status.insert(0, f"❌ OCR failed on page(s) {result.failed_pages} — see the markdown for details.")
    if result.missing_pages:
        status.insert(0, f"⚠️ Page(s) {result.missing_pages} were left unread — switch strategy to **auto**.")

    out_file = Path(tempfile.mkdtemp(prefix="pdf2md-")) / (Path(pdf_file).stem + ".md")
    out_file.write_text(md, encoding="utf-8")
    overlays = sorted(str(p) for p in overlay_dir.glob("*.png"))
    return md, "\n\n".join(status), str(out_file), overlays


# ---------------------------------------------------------------- image tab


def _infer(image, mode: str, query: str):
    """Run one image mode; return (text/markdown, overlay-image, status)."""
    if image is None:
        return "", None, "Drop an image first."
    try:
        with OcrClient() as client:
            raw = client.run(image, mode, query=query or None)
    except (RuntimeError, ValueError) as e:
        return "", None, f"❌ {e}"

    if not MODES[mode].grounded:
        return raw, None, "✅ done"

    clean = strip_grounding(raw)
    regions = parse_grounding(raw, image.width, image.height)
    overlay = draw_regions(image, regions) if regions else None
    n = sum(len(r.boxes) for r in regions)
    status = f"✅ {n} box(es) in {len(regions)} region(s)" if regions else "✅ done — no boxes in reply"
    return clean, overlay, status


# --------------------------------------------------------------- compare engines


def _ready_engines() -> list[str]:
    return backends.ready()


def _compare(image_path, chosen: list[str]):
    """Run each selected engine on one image and lay the outputs out side by side."""
    if not image_path:
        return "", "_Drop a page image first._"
    if not chosen:
        return "", "_Tick at least one engine. Engines with no endpoint configured aren't listed._"

    blocks: list[str] = []
    rows: list[str] = ["| engine | time | prose | tables | formulas |", "|---|---|---|---|---|"]
    for name in chosen:
        engine = backends.get(name)
        ok, reason = engine.available()
        if not ok:
            rows.append(f"| `{name}` | — | — | — | _{reason}_ |")
            continue
        try:
            t0 = time.perf_counter()
            content = engine.read(image_path)
            elapsed = time.perf_counter() - t0
        except Exception as e:
            rows.append(f"| `{name}` | — | — | — | _{type(e).__name__}: {e}_ |")
            continue
        finally:
            engine.close()

        rows.append(
            f"| `{name}` | {elapsed:.2f}s | {len(content.text)} chars | "
            f"{len(content.tables)} | {len(content.formulas)} |"
        )
        body = content.text or "_(no text returned)_"
        for i, t in enumerate(content.tables, 1):
            body += f"\n\n**table {i}**\n\n{t}"
        for i, f in enumerate(content.formulas, 1):
            body += f"\n\n**formula {i}**: `{f}`"
        blocks.append(f"### {name}  ·  {elapsed:.2f}s\n\n{body}")

    return "\n\n---\n\n".join(blocks), "\n".join(rows)


# ------------------------------------------------------------------- layout


def build() -> "gr.Blocks":
    ready = _ready_engines()
    with gr.Blocks(title="ocr-bench") as demo:
        gr.Markdown(
            "# ocr-bench\n"
            "Compare open-source OCR engines on the same page, or run the PDF pipeline.\n"
        )

        with gr.Tabs():
            with gr.Tab("Compare engines"):
                gr.Markdown(
                    "Run several engines on one page and read what each returned. Only "
                    f"engines that can run right now are listed — **{len(ready) or 'none'}** "
                    "of 11. Configure endpoints in `.env`, or install a local engine "
                    "(`pip install -e '.[local]'`), then restart."
                )
                with gr.Row():
                    with gr.Column(scale=2):
                        cmp_image = gr.Image(type="filepath", label="Page image", height=420)
                        cmp_engines = gr.CheckboxGroup(
                            choices=ready, value=ready[:3], label="Engines"
                        )
                        cmp_btn = gr.Button("Run", variant="primary", interactive=bool(ready))
                        cmp_table = gr.Markdown()
                    with gr.Column(scale=3):
                        cmp_out = gr.Markdown(label="Output")
                cmp_btn.click(_compare, inputs=[cmp_image, cmp_engines], outputs=[cmp_out, cmp_table])

        gr.Markdown(
            "## PDF → Markdown\n"
            "Pages with a text layer are read locally by "
            "[pdf-inspector](https://github.com/firecrawl/pdf-inspector) — instant, exact, no GPU. "
            "Pages without one go to **DeepSeek-OCR-2** at "
            f"`{settings.endpoint('deepseek-ocr').base_url or '(unset)'}` "
            f"(`{settings.endpoint('deepseek-ocr').model}`)."
        )

        with gr.Tabs():
            with gr.Tab("PDF → Markdown"):
                with gr.Row():
                    with gr.Column(scale=2):
                        pdf_file = gr.File(label="PDF", file_types=[".pdf"], type="filepath")
                        strategy = gr.Radio(
                            choices=[
                                ("auto — text layer where it exists, OCR where it doesn't", "auto"),
                                ("native — text layer only, never touch the GPU", "native"),
                                ("ocr — force every page through the model", "ocr"),
                            ],
                            value="auto",
                            label="Strategy",
                        )
                        with gr.Row():
                            select_pages = gr.Textbox(label="Pages", placeholder="all — or 1,3,5-10", scale=2)
                            dpi = gr.Slider(72, 400, value=settings.pdf_dpi, step=1, label="OCR DPI", scale=2)
                        page_markers = gr.Checkbox(value=True, label="Insert <!-- Page N --> markers")
                        with gr.Row():
                            inspect_btn = gr.Button("Inspect (free)")
                            convert_btn = gr.Button("Convert", variant="primary")
                        pdf_status = gr.Markdown()
                    with gr.Column(scale=3):
                        pdf_md = gr.Textbox(label="Markdown", lines=26, buttons=["copy"])
                        pdf_download = gr.File(label="Download .md")
                        gallery = gr.Gallery(label="Grounding overlays (OCR'd pages)", columns=2, height=300)

                inspect_btn.click(_inspect, inputs=pdf_file, outputs=pdf_status)
                convert_btn.click(
                    _convert,
                    inputs=[pdf_file, strategy, select_pages, dpi, page_markers],
                    outputs=[pdf_md, pdf_status, pdf_download, gallery],
                )

            with gr.Tab("Image modes"):
                gr.Markdown("Run a single DeepSeek-OCR-2 prompt mode against one image.")
                with gr.Row():
                    with gr.Column():
                        image = gr.Image(type="pil", label="Image", height=460)
                        mode = gr.Radio(choices=_CHOICES, value="markdown", label="Mode")
                        query = gr.Textbox(
                            label="Locate query", placeholder="text to find (locate mode only)", visible=False
                        )
                        run = gr.Button("Run OCR", variant="primary")
                        status = gr.Markdown()
                    with gr.Column():
                        text = gr.Textbox(label="Text / Markdown", lines=20, buttons=["copy"])
                        overlay = gr.Image(label="Grounding overlay", height=460)

                mode.change(lambda m: gr.update(visible=(m == "locate")), inputs=mode, outputs=query)
                run.click(_infer, inputs=[image, mode, query], outputs=[text, overlay, status])
    return demo


def launch(share: bool = False, server_port: int = 7860) -> None:
    build().launch(share=share, server_port=server_port)
