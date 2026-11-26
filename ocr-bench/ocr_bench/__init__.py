"""A benchmark for open-source OCR and document-parsing engines — and the PDF pipeline
it grew out of.

Eleven engines, one interface. Eight are document vision-LMs served behind an
OpenAI-compatible endpoint (DeepSeek-OCR, GLM-OCR, PaddleOCR-VL, MinerU2.5, dots.ocr,
olmOCR-2, HunyuanOCR, and Qwen3-VL as a generalist control); three run locally on a CPU
(PaddleOCR's PP-StructureV3 pipeline, RapidOCR, Tesseract) so there is always something
to compare against without a GPU.

They are scored against real human annotations — OmniDocBench's per-block text, table
HTML, formula LaTeX and reading order — on four axes that disagree with each other often
enough to be worth reporting separately:

    text edit distance · table TEDS · formula similarity · reading order

`bench.run()` is the whole benchmark; `backends.get(name).read(image)` is one engine on
one page. `pdf2md.convert()` is the original pipeline: read a PDF's own text layer
locally with pdf-inspector, and spend the GPU only on the pages that don't have one.
"""

from .backends import REGISTRY as ENGINES
from .bench import BenchResult, EngineResult, PageResult, run
from .client import OcrClient, VlmClient
from .datasets import Sample, ensure
from .metrics import PageScore, score_page
from .modes import MODES, Mode
from .parse import PageContent
from .pdf import NativePage, PdfInfo, classify, native_pages
from .pdf2md import PageOut, Pdf2MdResult, convert

__all__ = [
    # benchmark
    "ENGINES",
    "run",
    "BenchResult",
    "EngineResult",
    "PageResult",
    "Sample",
    "ensure",
    "PageContent",
    "PageScore",
    "score_page",
    # clients
    "VlmClient",
    "OcrClient",
    "MODES",
    "Mode",
    # pdf pipeline
    "convert",
    "Pdf2MdResult",
    "PageOut",
    "classify",
    "native_pages",
    "PdfInfo",
    "NativePage",
]
