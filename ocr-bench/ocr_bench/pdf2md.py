"""PDF → Markdown, routing each page to the cheapest thing that can actually read it.

The two halves of the pipeline have opposite strengths:

* **pdf-inspector** (Rust, local, ~milliseconds, no GPU) reads a page's embedded text
  layer *exactly* — the characters are the ones the author typed, not a guess. It is
  blind to pixels: for a scanned page it returns no markdown at all.
* **DeepSeek-OCR-2** (3B vision-LM on a remote GPU) reads anything, in human reading
  order, but costs a network round-trip and GPU seconds per page — and transcription is
  inference, so it can be wrong.

So: ask pdf-inspector first, page by page, and spend the GPU only on the pages it flags
as needing OCR. A born-digital PDF converts locally in milliseconds; a scan of the same
document goes through the model; a mixed PDF (a text report with scanned exhibits
appended) gets each page handled the right way in a single pass.

    strategy=auto     per-page routing — text layer where it exists, OCR where it doesn't
    strategy=native   pdf-inspector only; unreadable pages get a visible placeholder
    strategy=ocr      force every page through the model (baseline / A-B comparison)
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .client import OcrClient
from .config import Settings, settings
from .grounding import Region, parse_grounding, strip_grounding
from .pdf import PdfInfo, classify, native_pages, parse_page_spec, render_pages

STRATEGIES = ("auto", "native", "ocr")

# Sources a page's markdown can come from.
NATIVE = "native"  # pdf-inspector text layer
OCR = "ocr"  # DeepSeek-OCR-2
MISSING = "missing"  # needs OCR but strategy=native, so it was not attempted
FAILED = "failed"  # OCR was attempted and errored


@dataclass
class PageOut:
    """One converted page."""

    page: int  # 1-indexed
    markdown: str
    source: str  # NATIVE | OCR | MISSING | FAILED
    reasons: tuple[str, ...] = ()  # why OCR was needed, per pdf-inspector
    ms: int = 0
    error: str | None = None
    regions: list[Region] = field(default_factory=list)  # grounding boxes, OCR pages only


@dataclass
class Pdf2MdResult:
    path: str
    info: PdfInfo
    strategy: str
    pages: list[PageOut]
    elapsed_ms: int

    @property
    def ocr_pages(self) -> list[int]:
        return [p.page for p in self.pages if p.source == OCR]

    @property
    def native_page_numbers(self) -> list[int]:
        return [p.page for p in self.pages if p.source == NATIVE]

    @property
    def failed_pages(self) -> list[int]:
        return [p.page for p in self.pages if p.source == FAILED]

    @property
    def missing_pages(self) -> list[int]:
        return [p.page for p in self.pages if p.source == MISSING]

    def to_markdown(self, page_markers: bool = True) -> str:
        """Stitch the pages into one document.

        The marker comment matches pdf-inspector's own `--pages` output, so downstream
        tooling can split on it either way. Provenance stays out of the markdown — it's
        in `summary()` and `to_dict()`.
        """
        chunks = []
        for p in self.pages:
            body = p.markdown.strip()
            chunks.append(f"<!-- Page {p.page} -->\n\n{body}" if page_markers else body)
        return "\n\n".join(c for c in chunks if c.strip()) + "\n"

    def summary(self) -> str:
        i = self.info
        bits = [
            f"{Path(self.path).name}: {i.pdf_type} ({i.confidence:.0%} conf), "
            f"{i.page_count} page(s), strategy={self.strategy}",
            f"  detect {i.detect_ms} ms · total {self.elapsed_ms} ms",
            f"  native: {len(self.native_page_numbers)} page(s)   ocr: {len(self.ocr_pages)} page(s)",
        ]
        if i.pages_with_tables:
            bits.append(f"  tables on page(s): {list(i.pages_with_tables)}")
        if i.has_encoding_issues:
            bits.append("  ⚠ text layer has encoding issues — consider --strategy ocr")
        if self.missing_pages:
            bits.append(
                f"  ⚠ {len(self.missing_pages)} page(s) left unread (no text layer, "
                f"strategy=native): {self.missing_pages}"
            )
        if self.failed_pages:
            bits.append(f"  ✗ OCR failed on page(s): {self.failed_pages}")
        return "\n".join(bits)

    def to_dict(self) -> dict:
        i = self.info
        return {
            "path": self.path,
            "strategy": self.strategy,
            "pdf_type": i.pdf_type,
            "confidence": round(i.confidence, 4),
            "page_count": i.page_count,
            "title": i.title,
            "is_complex_layout": i.is_complex_layout,
            "pages_with_tables": list(i.pages_with_tables),
            "pages_with_columns": list(i.pages_with_columns),
            "has_encoding_issues": i.has_encoding_issues,
            "detect_ms": i.detect_ms,
            "elapsed_ms": self.elapsed_ms,
            "pages": [
                {
                    "page": p.page,
                    "source": p.source,
                    "reasons": list(p.reasons),
                    "ms": p.ms,
                    "error": p.error,
                    "chars": len(p.markdown),
                    "boxes": sum(len(r.boxes) for r in p.regions),
                    "markdown": p.markdown,
                }
                for p in self.pages
            ],
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)


def _ocr_page(client: OcrClient, page: int, image) -> PageOut:
    """OCR one rasterized page. Failures are captured, not raised — one bad page in a
    200-page scan should not throw away the other 199."""
    t0 = time.perf_counter()
    try:
        raw = client.run(image, "markdown")
    except (RuntimeError, ValueError) as e:
        return PageOut(
            page=page,
            markdown=f"> **[page {page}: OCR failed — {e}]**",
            source=FAILED,
            ms=int((time.perf_counter() - t0) * 1000),
            error=str(e),
        )
    return PageOut(
        page=page,
        markdown=strip_grounding(raw),
        source=OCR,
        ms=int((time.perf_counter() - t0) * 1000),
        regions=parse_grounding(raw, image.width, image.height),
    )


def _batched(items: list[int], size: int):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def convert(
    path: str | Path,
    strategy: str = "auto",
    select_pages: str | None = None,
    dpi: int | None = None,
    workers: int | None = None,
    overlay_dir: str | Path | None = None,
    cfg: Settings = settings,
    client: OcrClient | None = None,
) -> Pdf2MdResult:
    """Convert a PDF to Markdown. See the module docstring for what each strategy does.

    Pass `client` to reuse an open connection; otherwise one is opened lazily and only
    if some page actually needs OCR — so a born-digital PDF converts with no vLLM server
    configured at all.
    """
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}; choose from {', '.join(STRATEGIES)}")
    dpi = dpi or cfg.pdf_dpi
    workers = max(1, workers or cfg.pdf_workers)
    t0 = time.perf_counter()

    info = classify(path)
    selected = (
        parse_page_spec(select_pages, info.page_count)
        if select_pages
        else list(range(1, info.page_count + 1))
    )

    by_page: dict[int, PageOut] = {}
    if strategy == "ocr":
        todo = list(selected)
    else:
        for np_ in native_pages(path, selected):
            if np_.needs_ocr:
                by_page[np_.page] = PageOut(
                    page=np_.page,
                    markdown=f"> **[page {np_.page} needs OCR — {', '.join(np_.reasons) or 'no text layer'}]**",
                    source=MISSING,
                    reasons=np_.reasons,
                )
            else:
                by_page[np_.page] = PageOut(page=np_.page, markdown=np_.markdown, source=NATIVE)
        todo = [p for p, out in by_page.items() if out.source == MISSING] if strategy == "auto" else []

    if todo:
        owned = client is None
        client = client or OcrClient(cfg)
        try:
            # Rasterize in this thread (fast, and pdfium is not thread-safe) and fan the
            # slow part — the GPU round-trip — out to a pool. Batching by `workers` keeps
            # at most that many page bitmaps in memory at once.
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for batch in _batched(todo, workers):
                    rendered = list(render_pages(path, batch, dpi=dpi))
                    for out in pool.map(lambda pi: _ocr_page(client, pi[0], pi[1]), rendered):
                        prev = by_page.get(out.page)
                        out.reasons = out.reasons or (prev.reasons if prev else ())
                        by_page[out.page] = out
                    if overlay_dir:
                        _save_overlays(overlay_dir, rendered, by_page)
        finally:
            if owned:
                client.close()

    pages = [by_page[p] for p in selected if p in by_page]
    return Pdf2MdResult(
        path=str(path),
        info=info,
        strategy=strategy,
        pages=pages,
        elapsed_ms=int((time.perf_counter() - t0) * 1000),
    )


def _save_overlays(overlay_dir: str | Path, rendered: list, by_page: dict[int, PageOut]) -> None:
    """Draw grounding boxes on the rasterized pages we just OCR'd."""
    from .render import draw_regions

    out_dir = Path(overlay_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for page, image in rendered:
        out = by_page.get(page)
        if out and out.regions:
            draw_regions(image, out.regions).save(out_dir / f"page-{page:03d}.boxes.png")
