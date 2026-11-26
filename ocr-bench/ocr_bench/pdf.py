"""PDF front-end: classify + extract with pdf-inspector, rasterize with pypdfium2.

[pdf-inspector](https://github.com/firecrawl/pdf-inspector) is Firecrawl's Rust library
(PyO3 bindings) that reads a PDF's *own* text layer — no OCR, no GPU, single-digit
milliseconds — and converts it to Markdown. What it cannot do is read pixels: for a
scanned page it reports `needs_ocr` and returns no markdown. That's the seam this demo
sits on — see [pdf2md.py](pdf2md.py), which sends exactly those pages to DeepSeek-OCR-2.

**Page numbering.** pdf-inspector mixes conventions across its own API: `detect_pdf()`
returns `pages_needing_ocr` 1-indexed, `classify_pdf()` returns it 0-indexed, and
`PageMarkdown.page` is 0-indexed. Everything crossing out of this module is **1-indexed**
(page 1 = first page), matching what a person sees in a PDF reader and the `--select-pages`
flag. The 0-based conversion happens here and nowhere else.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

_INSTALL_HINT = (
    "PDF support needs pdf-inspector and pypdfium2:  pip install -e '.[pdf]'  "
    "(or: pip install pdf-inspector pypdfium2)"
)


def _pdf_inspector():
    try:
        import pdf_inspector
    except ImportError as e:  # pragma: no cover - environment problem, not logic
        raise RuntimeError(_INSTALL_HINT) from e
    return pdf_inspector


def _pdfium():
    try:
        import pypdfium2
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(_INSTALL_HINT) from e
    return pypdfium2


@dataclass(frozen=True)
class PdfInfo:
    """What pdf-inspector can tell us about a PDF before any extraction work."""

    pdf_type: str  # "text_based" | "scanned" | "image_based" | "mixed"
    page_count: int
    confidence: float
    pages_needing_ocr: tuple[int, ...]  # 1-indexed
    ocr_reasons: dict[int, tuple[str, ...]]  # 1-indexed page -> why it needs OCR
    title: str | None
    is_complex_layout: bool
    pages_with_tables: tuple[int, ...]  # 1-indexed
    pages_with_columns: tuple[int, ...]  # 1-indexed
    has_encoding_issues: bool
    detect_ms: int


@dataclass
class NativePage:
    """One page as read from the PDF's own text layer."""

    page: int  # 1-indexed
    markdown: str
    needs_ocr: bool
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_empty(self) -> bool:
        return not self.markdown.strip()


def _check(path: str | Path) -> str:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"PDF not found: {p}")
    return str(p)


def classify(path: str | Path) -> PdfInfo:
    """Detect the PDF's type and which pages have no readable text layer.

    Cheap (milliseconds) and OCR-free — this is what lets `pdf2md` decide per page
    whether the GPU is needed at all.
    """
    r = _pdf_inspector().detect_pdf(_check(path))
    # detect_pdf's pages_needing_ocr / ocr_reasons_by_page are already 1-indexed.
    return PdfInfo(
        pdf_type=r.pdf_type,
        page_count=r.page_count,
        confidence=r.confidence,
        pages_needing_ocr=tuple(r.pages_needing_ocr),
        ocr_reasons={p.page: tuple(p.reasons) for p in r.ocr_reasons_by_page},
        title=r.title,
        is_complex_layout=r.is_complex_layout,
        pages_with_tables=tuple(r.pages_with_tables),
        pages_with_columns=tuple(r.pages_with_columns),
        has_encoding_issues=r.has_encoding_issues,
        detect_ms=r.processing_time_ms,
    )


def native_pages(path: str | Path, pages: list[int] | None = None) -> list[NativePage]:
    """Per-page Markdown from the text layer. `pages` is 1-indexed; None means all.

    Font statistics are computed over the whole document by pdf-inspector, so heading
    levels stay consistent even when you ask for a subset.
    """
    pi = _pdf_inspector()
    zero_based = None if pages is None else [p - 1 for p in pages]
    result = pi.extract_pages_markdown(_check(path), pages=zero_based)

    reasons = {p.page: tuple(p.reasons) for p in result.ocr_reasons_by_page}  # 1-indexed
    out = []
    for pm in result.pages:
        n = pm.page + 1  # PageMarkdown.page is 0-indexed
        md = pm.markdown or ""
        # `needs_ocr` is the library's verdict; a blank text layer means the same thing
        # in practice (e.g. a page that is one big embedded figure).
        needs = bool(pm.needs_ocr) or not md.strip()
        why = reasons.get(n) or ((pm.ocr_reason,) if pm.ocr_reason else ())
        if needs and not why:
            why = ("no extractable text",)
        out.append(NativePage(page=n, markdown=md, needs_ocr=needs, reasons=why))
    return out


def page_count(path: str | Path) -> int:
    """Number of pages, via the cheapest call available."""
    return _pdf_inspector().classify_pdf(_check(path)).page_count


def render_pages(path: str | Path, pages: list[int], dpi: int = 200) -> Iterator[tuple[int, "object"]]:
    """Rasterize the given 1-indexed pages to PIL images at `dpi`, one at a time.

    A generator so a 500-page scan doesn't materialize 500 bitmaps at once. PDF user
    space is 72 dpi, hence the scale factor.
    """
    pdfium = _pdfium()
    doc = pdfium.PdfDocument(_check(path))
    try:
        n = len(doc)
        for p in pages:
            if not 1 <= p <= n:
                raise ValueError(f"page {p} out of range (PDF has {n} page(s))")
            yield p, doc[p - 1].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        doc.close()


def parse_page_spec(spec: str, total: int) -> list[int]:
    """Parse `1,3,5-10` into a sorted list of 1-indexed pages, bounded by `total`.

    Same syntax as pdf-inspector's own `--select-pages` flag.
    """
    pages: set[int] = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            if "-" in chunk:
                lo_s, hi_s = chunk.split("-", 1)
                lo, hi = int(lo_s), int(hi_s)
                if lo > hi:
                    raise ValueError(f"reversed range {chunk!r}")
                pages.update(range(lo, hi + 1))
            else:
                pages.add(int(chunk))
        except ValueError as e:
            raise ValueError(f"bad page spec {chunk!r} (expected forms: 3, 5-10): {e}") from e

    if not pages:
        raise ValueError(f"page spec {spec!r} selected no pages")
    bad = sorted(p for p in pages if not 1 <= p <= total)
    if bad:
        raise ValueError(f"page(s) {bad} out of range (PDF has {total} page(s))")
    return sorted(pages)
