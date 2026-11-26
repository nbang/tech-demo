"""Command-line entrypoint.

Benchmark:

    ocr-bench engines                                  # what can run right now, and why not
    ocr-bench download --dataset omnidocbench -n 20    # cache pages + annotations
    ocr-bench run --engines glm-ocr,rapidocr -n 20 -o results/run.json
    ocr-bench report results/run.json --csv results/run.csv
    ocr-bench read page.png --engine deepseek-ocr      # one page, one engine, see the output

The PDF pipeline this project grew out of, unchanged:

    ocr-bench pdf2md   report.pdf -o out.md   # text layer where it exists, OCR where it doesn't
    ocr-bench inspect  report.pdf             # which pages would need OCR (free, no GPU)
    ocr-bench markdown page.jpg               # single image through DeepSeek-OCR's modes
    ocr-bench ui                              # Gradio demo
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import backends, bench, datasets, report
from .client import OcrClient
from .config import settings
from .grounding import parse_grounding, strip_grounding
from .modes import MODES
from .render import draw_regions


def _engines(arg: str | None) -> list[str]:
    if not arg or arg == "all":
        return backends.names()
    if arg == "ready":
        ready = backends.ready()
        if not ready:
            raise SystemExit(
                "no engine is ready — configure an endpoint in .env or install a local "
                "engine (pip install -e '.[local]'). See `ocr-bench engines`."
            )
        return ready
    out = [x.strip() for x in arg.split(",") if x.strip()]
    if bad := [x for x in out if x not in backends.REGISTRY]:
        raise SystemExit(f"unknown engine(s): {', '.join(bad)}; known: {', '.join(backends.names())}")
    return out


# ---------------------------------------------------------------------------
# benchmark commands
# ---------------------------------------------------------------------------
def _cmd_engines(_args) -> int:
    print(f"{'engine':<15} {'where':<7} {'kind':<16} {'ready':<6} note")
    print("-" * 108)
    for b in backends.describe():
        ok, reason = b.available()
        note = b.note if ok else (reason or b.note)
        print(f"{b.name:<15} {b.location:<7} {b.kind:<16} {'yes' if ok else 'no':<6} {note}")
    print(
        "\nRemote engines need an endpoint (see .env.example); local ones need their extra "
        "installed.\nRun only what's ready with:  ocr-bench run --engines ready"
    )
    return 0


def _cmd_download(args) -> int:
    samples = datasets.ensure(
        args.dataset, args.limit, lang=args.lang, subset=args.subset, verbose=True
    )
    tables = sum(len(s.tables) for s in samples)
    formulas = sum(len(s.formulas) for s in samples)
    print(
        f"\n{len(samples)} pages cached under {settings.data_dir}/{args.dataset}/ "
        f"({tables} tables, {formulas} display formulas annotated)"
    )
    kinds: dict[str, int] = {}
    for s in samples:
        kinds[s.doc_type] = kinds.get(s.doc_type, 0) + 1
    print("  " + ", ".join(f"{k}: {v}" for k, v in sorted(kinds.items())))
    return 0


def _cmd_run(args) -> int:
    engines = _engines(args.engines)
    result = bench.run(
        engines,
        dataset=args.dataset,
        limit=args.limit,
        lang=args.lang,
        subset=args.subset,
        workers=args.workers,
        verbose=not args.quiet,
    )
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(result.to_json(), encoding="utf-8")
        print(f"\nraw results → {out}", file=sys.stderr)
    if args.csv:
        print(f"csv → {report.write_csv(result, args.csv)}", file=sys.stderr)
    print("\n" + report.render(result))
    # Non-zero if nothing actually ran, so CI notices an all-skipped run.
    return 0 if any(e.n_ok for e in result.engines) else 1


def _cmd_report(args) -> int:
    result = bench.BenchResult.from_json(Path(args.path).read_text(encoding="utf-8"))
    if args.csv:
        print(f"csv → {report.write_csv(result, args.csv)}", file=sys.stderr)
    print(report.render(result))
    return 0


def _cmd_read(args) -> int:
    """Run one engine on one image and show what the scorer would see."""
    b = backends.get(args.engine)
    ok, reason = b.available()
    if not ok:
        raise SystemExit(f"{args.engine} is not available: {reason}")
    try:
        content = b.read(args.image)
    finally:
        b.close()

    if args.raw:
        print(content.raw)
        return 0
    print(content.text)
    for i, t in enumerate(content.tables, 1):
        print(f"\n--- table {i} ---\n{t}")
    for i, f in enumerate(content.formulas, 1):
        print(f"\n--- formula {i} ---\n{f}")
    print(
        f"\n— {len(content.text)} chars of prose, {len(content.tables)} table(s), "
        f"{len(content.formulas)} formula(s) —",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# the PDF pipeline (carried over unchanged)
# ---------------------------------------------------------------------------
def _run_mode(args) -> int:
    from PIL import Image

    mode = args.cmd
    with OcrClient() as client:
        text = client.run(args.image, mode, query=getattr(args, "query", None))

    grounded = MODES[mode].grounded
    clean = strip_grounding(text) if grounded else text
    print(clean)

    if grounded:
        with Image.open(args.image) as im:
            w, h = im.size
        regions = parse_grounding(text, w, h)
        if regions:
            n = sum(len(r.boxes) for r in regions)
            print(f"\n— {n} box(es) across {len(regions)} region(s) —", file=sys.stderr)
            out = args.overlay or str(Path(args.image).with_suffix("")) + f".{mode}.boxes.png"
            draw_regions(args.image, regions).save(out)
            print(f"overlay → {out}", file=sys.stderr)
        else:
            print("— no grounding boxes in the reply —", file=sys.stderr)

    if args.out:
        Path(args.out).write_text(clean, encoding="utf-8")
        print(f"text → {args.out}", file=sys.stderr)
    return 0


def _run_pdf2md(args) -> int:
    from .pdf2md import convert

    result = convert(
        args.pdf,
        strategy=args.strategy,
        select_pages=args.select_pages,
        dpi=args.dpi,
        workers=args.workers,
        overlay_dir=args.overlay_dir,
    )

    if args.json:
        print(result.to_json())
    else:
        print(result.to_markdown(page_markers=not args.no_page_markers))
    print(result.summary(), file=sys.stderr)

    if args.out:
        Path(args.out).write_text(result.to_markdown(page_markers=not args.no_page_markers), encoding="utf-8")
        print(f"markdown → {args.out}", file=sys.stderr)
    if args.overlay_dir and result.ocr_pages:
        print(f"overlays → {args.overlay_dir}/", file=sys.stderr)

    # Non-zero when some page never got read, so scripts notice instead of shipping a
    # markdown file with holes in it.
    return 1 if (result.failed_pages or result.missing_pages) else 0


def _run_inspect(args) -> int:
    import json
    from dataclasses import asdict

    from .pdf import classify

    i = classify(args.pdf)
    if args.json:
        data = asdict(i)
        data["confidence"] = round(i.confidence, 4)
        # JSON object keys must be strings; the tuples become lists via `default`.
        data["ocr_reasons"] = {str(p): list(r) for p, r in i.ocr_reasons.items()}
        print(json.dumps(data, indent=2, default=list))
        return 0

    print(f"{args.pdf}")
    print(f"  type            {i.pdf_type}  ({i.confidence:.0%} confidence)")
    print(f"  pages           {i.page_count}")
    print(f"  title           {i.title or '—'}")
    print(f"  detect time     {i.detect_ms} ms")
    print(f"  complex layout  {i.is_complex_layout}")
    print(f"  tables on       {list(i.pages_with_tables) or '—'}")
    print(f"  columns on      {list(i.pages_with_columns) or '—'}")
    print(f"  encoding issues {i.has_encoding_issues}")
    if i.pages_needing_ocr:
        print(f"  needs OCR       {list(i.pages_needing_ocr)}")
        for page, reasons in sorted(i.ocr_reasons.items()):
            print(f"    page {page}: {', '.join(reasons)}")
        print(f"\n  → {len(i.pages_needing_ocr)}/{i.page_count} page(s) would go to the model "
              f"under --strategy auto.")
    else:
        print("  needs OCR       none — `pdf2md --strategy native` converts this fully offline.")
    return 0


def _launch_ui(args) -> int:
    try:
        from .ui import launch
    except ImportError:
        print("Gradio not installed. Run:  pip install -e '.[ui]'", file=sys.stderr)
        return 1
    launch(share=args.share, server_port=args.port)
    return 0


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="ocr-bench",
        description="Benchmark open-source OCR / document-parsing engines against "
        "OmniDocBench ground truth — text edit distance, table TEDS, formula similarity "
        "and reading order — plus the PDF→Markdown pipeline this grew out of.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    # --- benchmark ---
    eng = sub.add_parser("engines", help="List engines and whether each can run right now.")
    eng.set_defaults(func=_cmd_engines)

    def _add_slice(sp):
        sp.add_argument("--dataset", choices=list(datasets.DATASETS), default="omnidocbench",
                        help="omnidocbench (standard, annotated) or omniai (small, adds JSON/KIE).")
        sp.add_argument("-n", "--limit", type=int, default=settings.limit,
                        help=f"Pages to score (default {settings.limit}).")
        sp.add_argument("--lang", help="OmniDocBench only: en, zh, zh-tw, mixed (default: all).")
        sp.add_argument("--subset", default="v1.5",
                        help="OmniDocBench only: v1.5 (default), equation_hard, layout_hard, "
                             "table_hard, or all.")

    dl = sub.add_parser("download", help="Cache benchmark pages and their annotations.")
    _add_slice(dl)
    dl.set_defaults(func=_cmd_download)

    run = sub.add_parser("run", help="Run the benchmark and print the leaderboard.")
    _add_slice(run)
    run.add_argument("--engines", default="ready",
                     help="Comma list of engine keys, or 'ready' (default: everything that "
                          "can run) or 'all'.")
    run.add_argument("--workers", type=int, default=None,
                     help=f"Concurrent requests per remote engine (default {settings.workers}). "
                          "Use 1 for clean per-page latency.")
    run.add_argument("-o", "--out", help="Write raw per-page results JSON here.")
    run.add_argument("--csv", help="Write a flat one-row-per-(engine,page) CSV here.")
    run.add_argument("--quiet", action="store_true", help="Suppress per-engine progress.")
    run.set_defaults(func=_cmd_run)

    rep = sub.add_parser("report", help="Re-render the tables from a saved results JSON.")
    rep.add_argument("path")
    rep.add_argument("--csv", help="Also write the flat CSV.")
    rep.set_defaults(func=_cmd_report)

    rd = sub.add_parser("read", help="Run one engine on one image and print what it produced.")
    rd.add_argument("image")
    rd.add_argument("--engine", required=True, choices=backends.names())
    rd.add_argument("--raw", action="store_true", help="Print the untouched reply, before parsing.")
    rd.set_defaults(func=_cmd_read)

    # --- PDF pipeline ---
    pdf = sub.add_parser(
        "pdf2md",
        help="PDF → Markdown. Uses the PDF's text layer where it exists and OCR where it doesn't.",
        description="Convert a PDF to Markdown. `auto` (default) reads each page's embedded "
        "text layer with pdf-inspector — instant, exact, no GPU — and sends only the pages "
        "that have no text layer to DeepSeek-OCR.",
    )
    pdf.add_argument("pdf", help="Path to a PDF file.")
    pdf.add_argument("-o", "--out", help="Write the markdown to this file (also printed to stdout).")
    pdf.add_argument(
        "--strategy", choices=["auto", "native", "ocr"], default="auto",
        help="auto: text layer + OCR per page (default). native: text layer only, no GPU. "
        "ocr: force every page through the model.",
    )
    pdf.add_argument("--select-pages", metavar="SPEC", help="Only these pages, e.g. 1,3,5-10 (1-indexed).")
    pdf.add_argument("--dpi", type=int, default=None,
                     help=f"Rasterization DPI for OCR'd pages (default {settings.pdf_dpi}).")
    pdf.add_argument("--workers", type=int, default=None,
                     help=f"OCR requests in flight at once (default {settings.pdf_workers}).")
    pdf.add_argument("--overlay-dir", metavar="DIR",
                     help="Save a grounding-box overlay PNG per OCR'd page into DIR.")
    pdf.add_argument("--no-page-markers", action="store_true",
                     help="Omit the <!-- Page N --> separators.")
    pdf.add_argument("--json", action="store_true",
                     help="Print per-page JSON (source, timing, boxes, markdown) instead of markdown.")
    pdf.set_defaults(func=_run_pdf2md)

    insp = sub.add_parser(
        "inspect", help="Classify a PDF and show which pages would need OCR (no extraction, no GPU)."
    )
    insp.add_argument("pdf", help="Path to a PDF file.")
    insp.add_argument("--json", action="store_true")
    insp.set_defaults(func=_run_inspect)

    for name, mode in MODES.items():
        sp = sub.add_parser(name, help=mode.help)
        sp.add_argument("image", help="Path to an image file (png/jpg/webp/…).")
        sp.add_argument("-o", "--out", help="Write the text/markdown to this file.")
        if mode.grounded:
            sp.add_argument("--overlay", help="Where to save the box-overlay PNG (default: alongside input).")
        if name == "locate":
            sp.add_argument("-q", "--query", required=True, help="Text/phrase to locate in the image.")
        sp.set_defaults(func=_run_mode)

    ui = sub.add_parser("ui", help="Launch the Gradio drag-and-drop web demo.")
    ui.add_argument("--port", type=int, default=7860)
    ui.add_argument("--share", action="store_true", help="Create a public Gradio share link.")
    ui.set_defaults(func=_launch_ui)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
