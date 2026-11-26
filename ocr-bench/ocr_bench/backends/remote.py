"""The document VLMs, each behind its own OpenAI-compatible server.

Every engine here is `vllm serve <model>` on some port, so they share one transport, one
image encoding, and one set of decoding parameters. The only thing that varies is the
prompt — and each prompt below is the one its authors actually specify, quoted from the
model card, not one we invented. Using a generic "convert this to markdown" on a model
trained to answer `OCR:` would measure prompt mismatch, not OCR quality.

**A caveat worth reading before you trust the numbers.** Several of these models are, in
their raw form, *element-level* recognizers: their published leaderboard scores come from
an SDK that first runs layout detection, then calls the model once per detected region,
then assembles Markdown. This benchmark sends one whole page in one call, because that's
the interface every one of them exposes over vLLM and the only way to compare them
like-for-like. For PaddleOCR-VL and GLM-OCR especially, expect numbers *below* their
published ones — you are measuring single-call whole-page parsing, which is a different
(and harder) task than what the leaderboard measures. Each affected engine says so in its
`note`, and the note is printed in the report.
"""

from __future__ import annotations

from ..client import VlmClient
from ..config import settings
from ..parse import PageContent, from_dots_json, from_markdown, from_unlimited_blocks
from .base import Backend

# ---------------------------------------------------------------------------
# Prompts, each from its model's own documentation.
# ---------------------------------------------------------------------------

# huggingface.co/deepseek-ai/DeepSeek-OCR-2 — the grounded markdown mode.
DEEPSEEK_PROMPT = "<|grounding|>Convert the document to markdown."

# huggingface.co/baidu/Unlimited-OCR-2 — the SGLang client's `build_content()` for one
# page. The card uses the same "Multi page parsing." instruction for a single page, with
# the `<PAGE><image>` placeholders written into the text and the image part sent first.
UNLIMITED_PROMPT = "<PAGE><image>Multi page parsing."

# huggingface.co/zai-org/GLM-OCR — "Prompt Limited": the model accepts exactly
# {"text": "Text Recognition:", "formula": ..., "table": ...} plus JSON-schema extraction.
GLM_PROMPT = "Text Recognition:"

# huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6 — PROMPTS["ocr"].
PADDLEVL_PROMPT = "OCR:"

# huggingface.co/dots-studio/dots.ocr — `prompt_layout_all_en`, verbatim. Returns one
# JSON object per page, so it is parsed by `from_dots_json` rather than as Markdown.
DOTS_PROMPT = """Please output the layout information from the PDF image, including each layout element's bbox, its category, and the corresponding text content within the bbox.

1. Bbox format: [x1, y1, x2, y2]

2. Layout Categories: The possible categories are ['Caption', 'Footnote', 'Formula', 'List-item', 'Page-footer', 'Page-header', 'Picture', 'Section-header', 'Table', 'Text', 'Title'].

3. Text Extraction & Formatting Rules:
    - Picture: For the 'Picture' category, the text field should be omitted.
    - Formula: Format its text as LaTeX.
    - Table: Format its text as HTML.
    - All Others (Text, Title, etc.): Format their text as Markdown.

4. Constraints:
    - The output text must be the original text from the image, with no translation.
    - All layout elements must be sorted according to human reading order.

5. Final Output: The entire output must be a single JSON object.
"""

# github.com/allenai/olmocr — `build_no_anchoring_v4_yaml_prompt()`, verbatim. The reply
# opens with YAML front matter, which `from_markdown` strips before scoring.
OLMOCR_PROMPT = (
    "Attached is one page of a document that you must process. "
    "Just return the plain text representation of this document as if you were reading it naturally. "
    "Convert equations to LateX and tables to HTML.\n"
    "If there are any figures or charts, label them with the following markdown syntax "
    "![Alt text describing the contents of the figure](page_startx_starty_width_height.png)\n"
    "Return your output as markdown, with a front matter section on top specifying values for the "
    "primary_language, is_rotation_valid, rotation_correction, is_table, and is_diagram parameters."
)

# huggingface.co/tencent/HunyuanOCR — the default doc-parsing prompt from the model card.
HUNYUAN_PROMPT = (
    "提取文档图片中正文的所有信息用markdown格式表示，其中页眉、页脚部分忽略，"
    "表格用html格式表达，文档中公式用latex格式表示，按照阅读顺序组织进行解析。"
)

# The generalist control. Qwen3-VL has no OCR-specific prompt, so it gets a neutral
# instruction spelling out the same output contract the specialists were trained on —
# which is exactly the point of including it: how much does OCR-specific training buy?
GENERIC_PROMPT = (
    "Convert this document page to Markdown. Transcribe all text in natural reading order. "
    "Output tables as HTML and display formulas as LaTeX. Ignore page headers, page footers "
    "and page numbers. Do not summarize, translate, or add commentary."
)


# --- structured extraction (KIE) ---------------------------------------------------
# A second, different task: hand the model a JSON schema and ask for conforming JSON.
# `{schema}` is substituted textually, never with str.format — a JSON schema is full of
# braces and would blow up any format call.

# GLM-OCR documents this exact lead-in for its information-extraction mode.
GLM_KIE_PROMPT = "请按下列JSON格式输出图中信息:\n{schema}"

GENERIC_KIE_PROMPT = (
    "Extract the information from this document image.\n"
    "Return ONLY a JSON object conforming to the schema below — no prose, no code fence, "
    "no explanation. Use the document's own values; leave a field empty if it is absent.\n"
    "Schema:\n{schema}"
)


class VlmBackend(Backend):
    """One served document model: an endpoint, a prompt, and a way to parse the reply."""

    location = "remote"
    precision = "as served (bf16)"
    prompt: str = GENERIC_PROMPT
    #: extra vLLM sampling fields this model's authors specify
    extra_body: dict = {}
    #: prompt for schema-driven extraction, or None if the model has no such mode
    kie_prompt: str | None = GENERIC_KIE_PROMPT
    #: send the image part before the text part (only where the model card does)
    image_first: bool = False

    def __init__(self):
        self._client = None

    @property
    def endpoint(self):
        return settings.endpoint(self.name)

    def available(self) -> tuple[bool, str]:
        if not self.endpoint.configured:
            return False, f"no endpoint — set OCRB_{_ENV_KEY[self.name]}_BASE_URL"
        return True, ""

    def _get_client(self) -> VlmClient:
        if self._client is None:
            ep = self.endpoint
            self._client = VlmClient(
                base_url=ep.base_url,
                model=ep.model,
                api_key=settings.api_key,
                extra_body=self.extra_body,
                image_first=self.image_first,
            )
        return self._client

    def parse(self, reply: str) -> PageContent:
        return from_markdown(reply)

    def read(self, image_path: str) -> PageContent:
        return self.parse(self._get_client().complete(image_path, self.prompt))

    def kie(self, image_path: str, json_schema: str) -> str | None:
        if not self.kie_prompt:
            return None
        prompt = self.kie_prompt.replace("{schema}", json_schema)
        return self._get_client().complete(image_path, prompt)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


class DeepSeekOcr(VlmBackend):
    name = "deepseek-ocr"
    kind = "3B VLM"
    params = 3.39
    prompt = DEEPSEEK_PROMPT
    note = "grounded markdown; reply carries <|ref|>/<|det|> boxes, stripped before scoring"


class UnlimitedOcr(VlmBackend):
    """Baidu Unlimited-OCR-2 — 3B, DeepSeek-OCR lineage, sparse sliding-window attention.

    Not served by stock vLLM: the card ships a patched SGLang wheel and a client that sends
    non-OpenAI fields (`custom_params`, `images_config`, a serialized logit processor).
    They are passed through verbatim so the model is run the way its authors evaluate it.
    """

    name = "unlimited-ocr"
    kind = "3B VLM"
    params = 3.34
    prompt = UNLIMITED_PROMPT
    kie_prompt = None  # the card documents parsing only
    image_first = True

    @property
    def extra_body(self) -> dict:  # type: ignore[override]
        body = {
            "skip_special_tokens": False,
            "images_config": {"crop_mode": True},  # gundam tiling, the single-page default
            "custom_params": {
                "ngram_size": 35,
                "window_size": 128,  # the card's single-page value (1024 is multi-page)
                "page_token_id": 128827,
                "eos_token_id": 1,
                "max_page_tokens": 20000,
            },
        }
        if settings.unlimited_ngram_processor:
            body["custom_logit_processor"] = settings.unlimited_ngram_processor
        return body

    @property
    def note(self) -> str:  # type: ignore[override]
        base = "patched SGLang server (not vLLM); single page, gundam tiling"
        if not settings.unlimited_ngram_processor:
            return base + "; NO n-gram anti-loop processor — set OCRB_UNLIMITED_NGRAM_PROCESSOR"
        return base

    def parse(self, reply: str) -> PageContent:
        # `<BLOCK>label[box]<FORK>text` blocks; `<PAGE>` and control tokens are dropped.
        return from_unlimited_blocks(reply)


class GlmOcr(VlmBackend):
    name = "glm-ocr"
    kind = "0.9B VLM"
    params = 1.11
    prompt = GLM_PROMPT
    kie_prompt = GLM_KIE_PROMPT
    note = "element-level prompt set; official page-level parsing uses the GLM-OCR SDK"


class PaddleOcrVl(VlmBackend):
    name = "paddleocr-vl"
    kind = "0.9B VLM"
    params = 0.96
    prompt = PADDLEVL_PROMPT
    note = "single-call whole page; published scores come from the PP-StructureV3 pipeline"


class DotsOcr(VlmBackend):
    name = "dots-ocr"
    kind = "1.7B VLM"
    params = 3.04
    prompt = DOTS_PROMPT
    kie_prompt = None  # its prompt set covers layout parsing, not schema extraction
    note = "returns layout JSON (bbox + category + text), assembled here in reading order"

    def parse(self, reply: str) -> PageContent:
        return from_dots_json(reply)


class OlmOcr(VlmBackend):
    name = "olmocr"
    kind = "7B VLM"
    params = 8.29
    prompt = OLMOCR_PROMPT
    note = "olmOCR v4 prompt; YAML front matter stripped before scoring"


class HunyuanOcr(VlmBackend):
    name = "hunyuan-ocr"
    kind = "1B VLM"
    params = 1.12
    prompt = HUNYUAN_PROMPT
    # The model card pins repetition_penalty=1.08 / top_p=1.0 with its doc-parse prompt.
    extra_body = {"repetition_penalty": 1.08, "top_p": 1.0}
    note = "Chinese-language doc-parse prompt (the model's own default), tables as HTML"


class Qwen3Vl(VlmBackend):
    name = "qwen3-vl"
    kind = "8B VLM"
    params = 8.77
    prompt = GENERIC_PROMPT
    note = "generalist control — not OCR-specialized; shows what the specialists buy you"


class MinerU(VlmBackend):
    """MinerU2.5 is two passes, not one prompt.

    It detects layout on a downsampled image, then recognizes each region at native
    resolution. That orchestration lives in opendatalab's `mineru-vl-utils`, which speaks
    to a plain vLLM server — so the endpoint is configured like every other engine here,
    but the calls are driven by their client rather than by our prompt.
    """

    name = "mineru"
    kind = "1.2B VLM"
    params = 1.16
    prompt = ""  # not prompt-driven
    kie_prompt = None  # the two-pass client exposes parsing only
    note = "two-pass (layout then recognize) via mineru-vl-utils; needs the [mineru] extra"

    def available(self) -> tuple[bool, str]:
        ok, reason = super().available()
        if not ok:
            return ok, reason
        try:
            import mineru_vl_utils  # noqa: F401
        except ImportError:
            return False, "pip install 'ocr-bench[mineru]'"
        return True, ""

    def _get_client(self):
        if self._client is None:
            from mineru_vl_utils import MinerUClient

            ep = self.endpoint
            # mineru-vl-utils wants the server root, not the /v1 route.
            root = ep.base_url[: -len("/v1")] if ep.base_url.endswith("/v1") else ep.base_url
            self._client = MinerUClient(backend="http-client", server_url=root)
        return self._client

    def read(self, image_path: str) -> PageContent:
        from PIL import Image

        from ..parse import from_mineru_blocks

        with Image.open(image_path) as im:
            blocks = self._get_client().two_step_extract(im.convert("RGB"))
        return from_mineru_blocks(blocks)

    def close(self) -> None:
        self._client = None


# Maps engine name to the env-var stem in config.py, for the "how do I enable this" hint.
_ENV_KEY = {
    "deepseek-ocr": "DEEPSEEK",
    "glm-ocr": "GLM",
    "paddleocr-vl": "PADDLEVL",
    "mineru": "MINERU",
    "dots-ocr": "DOTS",
    "olmocr": "OLMOCR",
    "hunyuan-ocr": "HUNYUAN",
    "qwen3-vl": "QWENVL",
    "unlimited-ocr": "UNLIMITED",
}
