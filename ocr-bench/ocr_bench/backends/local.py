"""Engines that run on this machine, with no GPU and no server.

These exist so the benchmark says something useful before you have a GPU box, and so the
document VLMs have a floor to be measured against. They are not the same class of tool:

* **PP-StructureV3** is a real document-parsing *pipeline* — layout detection, table
  structure recognition, reading-order sorting, Markdown assembly — assembled from small
  specialized models. It is the strongest thing here that runs on a CPU, and the fairest
  local comparison for the VLMs.
* **RapidOCR** is PP-OCR's detector+recognizer exported to ONNX. It returns text lines
  and nothing else: no layout, no tables, no reading order beyond top-to-bottom.
* **Tesseract** is the floor — 1985 technology, still the default in a lot of production
  pipelines, and worth seeing next to a 2026 VLM.

The last two have no notion of a table or a formula, so those metrics come back as "—"
for them rather than as zero. Scoring a line-level OCR engine 0.0 on table structure
would suggest it tried and failed; it never tried.
"""

from __future__ import annotations

from ..parse import PageContent, from_lines, from_markdown
from .base import Backend


class PpStructureV3(Backend):
    """PaddleOCR's document-parsing pipeline (PP-StructureV3) → Markdown."""

    name = "pp-structure"
    location = "local"
    kind = "pipeline (CPU)"
    note = "layout + table + reading-order pipeline; first run downloads several models"

    def __init__(self):
        self._pipeline = None

    def available(self) -> tuple[bool, str]:
        try:
            import paddleocr  # noqa: F401
        except ImportError:
            return False, "pip install 'ocr-bench[paddle]'"
        return True, ""

    def _get(self):
        if self._pipeline is None:
            from paddleocr import PPStructureV3

            self._pipeline = PPStructureV3()
        return self._pipeline

    def read(self, image_path: str) -> PageContent:
        results = self._get().predict(image_path)
        parts: list[str] = []
        for res in results:
            md = getattr(res, "markdown", None)
            # `markdown` is a dict of per-page fragments in 3.x and a plain string in
            # some builds; accept either rather than pinning a patch version.
            if isinstance(md, dict):
                text = md.get("markdown_texts") or md.get("markdown_text") or ""
            else:
                text = md or ""
            if text:
                parts.append(str(text))
        return from_markdown("\n\n".join(parts))

    def close(self) -> None:
        self._pipeline = None


class RapidOcr(Backend):
    """PP-OCR detection + recognition via ONNX Runtime — text lines only."""

    name = "rapidocr"
    location = "local"
    kind = "det+rec (ONNX)"
    # PP-OCRv6 small det + rec + the mobile angle classifier: 31.7 MB of fp32 ONNX
    params = 0.008
    precision = "fp32 (ONNX)"
    structured = False
    note = ("for single lines / cropped regions, not full pages: no reading order, layout, "
            "tables or formulas (those score as n/a, not 0)")

    def __init__(self):
        self._engine = None

    def available(self) -> tuple[bool, str]:
        try:
            import rapidocr  # noqa: F401
        except ImportError:
            return False, "pip install 'ocr-bench[local]'"
        return True, ""

    def _get(self):
        if self._engine is None:
            from rapidocr import RapidOCR as _RapidOCR

            self._engine = _RapidOCR()
        return self._engine

    def read(self, image_path: str) -> PageContent:
        result = self._get()(image_path)
        # A page with no detected text returns an object whose `txts` is None.
        return from_lines(list(getattr(result, "txts", None) or []))

    def close(self) -> None:
        self._engine = None


class Tesseract(Backend):
    """The baseline everything else should beat."""

    name = "tesseract"
    location = "local"
    kind = "classic OCR"
    precision = "n/a (LSTM, tessdata)"
    structured = False
    note = "line-level only; needs the tesseract binary (brew install tesseract) + langs"

    #: Tesseract needs to be told which scripts to load; these cover the corpus.
    langs = "eng+chi_sim"

    def available(self) -> tuple[bool, str]:
        try:
            import pytesseract
        except ImportError:
            return False, "pip install 'ocr-bench[tesseract]'"
        try:
            pytesseract.get_tesseract_version()
        except Exception:
            return False, "tesseract binary not on PATH (brew install tesseract)"
        return True, ""

    def read(self, image_path: str) -> PageContent:
        import pytesseract
        from PIL import Image

        with Image.open(image_path) as im:
            try:
                text = pytesseract.image_to_string(im, lang=self.langs)
            except Exception:
                # Missing a language pack shouldn't void the whole run; English alone
                # still produces a usable (worse) reading of a Chinese page.
                text = pytesseract.image_to_string(im)
        return from_lines(text.splitlines())

