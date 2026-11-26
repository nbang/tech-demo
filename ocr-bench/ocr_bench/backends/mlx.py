"""The document VLMs again, run in-process on Apple Silicon through mlx-vlm.

Same models, same prompts, same parsers as `remote.py`; only the runtime changes. Each
engine loads an 8-bit MLX build of its model (an mlx-community conversion where one
exists, otherwise one converted locally with `mlx_vlm.convert -q --q-bits 8`), so a Mac
can score them without a GPU server.

They run in-process rather than behind `mlx_vlm.server` because the 0.8.0 server fails
image requests for some of these models ("There is no Stream(gpu, …) in current thread":
its vision cache hashes the image on a thread without an MLX stream).

Which build each engine loads is overridable per engine, e.g.
`OCRB_GLM_MLX_MODEL=mlx-community/GLM-OCR-bf16`. Builds that have no mlx-community 8-bit
upload default to `models/<dir>` inside the project; see the README for the one-line
conversion.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import settings
from ..parse import PageContent, from_dots_json, from_markdown, from_unlimited_blocks
from .base import Backend
from .remote import DEEPSEEK_PROMPT, DOTS_PROMPT, GLM_PROMPT, HUNYUAN_PROMPT, PADDLEVL_PROMPT

_PROJECT = Path(__file__).resolve().parent.parent.parent


class MlxVlmBackend(Backend):
    location = "local"
    precision = "8-bit"
    #: env stem: OCRB_<env_key>_MLX_MODEL overrides `default_model`
    env_key: str = ""
    #: an HF repo id, or a directory under the project's models/ (locally converted)
    default_model: str = ""
    prompt: str = ""
    #: extra sampling the model's authors specify (passed to mlx_vlm.generate)
    gen_kwargs: dict = {}
    #: extra arguments for mlx_vlm.load
    load_kwargs: dict = {}

    def __init__(self):
        self._loaded = None

    @property
    def model_id(self) -> str:
        override = os.getenv(f"OCRB_{self.env_key}_MLX_MODEL", "").strip()
        if override:
            return override
        if self.default_model.startswith("models/"):
            return str(_PROJECT / self.default_model)
        return self.default_model

    def available(self) -> tuple[bool, str]:
        try:
            import mlx_vlm  # noqa: F401
        except ImportError:
            return False, "pip install 'ocr-bench[mlx]' (Apple Silicon only)"
        if self.default_model.startswith("models/") and not os.getenv(f"OCRB_{self.env_key}_MLX_MODEL"):
            if not Path(self.model_id).is_dir():
                return False, f"no 8-bit build at {self.default_model}/ — convert it (README) or set OCRB_{self.env_key}_MLX_MODEL"
        return True, ""

    def _get(self):
        if self._loaded is None:
            from mlx_vlm import apply_chat_template, load

            model, processor = load(self.model_id, **self.load_kwargs)
            prompt = apply_chat_template(processor, model.config, self.prompt, num_images=1)
            self._loaded = (model, processor, prompt)
        return self._loaded

    def parse(self, reply: str) -> PageContent:
        return from_markdown(reply)

    def read(self, image_path: str) -> PageContent:
        from mlx_vlm import generate

        model, processor, prompt = self._get()
        out = generate(
            model, processor, prompt, image=[image_path],
            max_tokens=settings.max_tokens, temperature=settings.temperature, **self.gen_kwargs,
        )
        return self.parse(out.text)

    def close(self) -> None:
        self._loaded = None


class UnlimitedOcrMlx(MlxVlmBackend):
    """Baidu Unlimited-OCR-2. mlx-vlm's processor writes the `<PAGE><image>` prefix itself,
    so the prompt is the bare instruction from the MLX model card."""

    name = "unlimited-ocr-mlx"
    kind = "VLM (MLX)"
    params = 3.34
    env_key = "UNLIMITED"
    default_model = "mlx-community/Unlimited-OCR-2-8bit"
    prompt = "Multi page parsing."
    note = "community 8-bit port, not Baidu's SGLang runtime (no anti-loop processor)"

    def parse(self, reply: str) -> PageContent:
        return from_unlimited_blocks(reply)


class DeepSeekOcrMlx(MlxVlmBackend):
    name = "deepseek-ocr-mlx"
    kind = "VLM (MLX)"
    params = 3.39
    env_key = "DEEPSEEK"
    default_model = "mlx-community/DeepSeek-OCR-2-8bit"
    prompt = DEEPSEEK_PROMPT
    # mlx-vlm ships its own DeepSeek-OCR-2 processor, but by default it passes
    # trust_remote_code=True, which makes transformers import the repo's torch code and
    # fail without torch (then mlx-vlm silently falls back and errors). Opting out keeps
    # mlx-vlm's processor.
    load_kwargs = {"trust_remote_code": False}
    note = "DeepSeek-OCR-2, grounded markdown; boxes stripped before scoring"


class GlmOcrMlx(MlxVlmBackend):
    name = "glm-ocr-mlx"
    kind = "VLM (MLX)"
    params = 1.11
    env_key = "GLM"
    default_model = "mlx-community/GLM-OCR-8bit"
    prompt = GLM_PROMPT
    note = "element-level prompt on a whole page; official page parsing uses the GLM-OCR SDK"


class DotsOcrMlx(MlxVlmBackend):
    name = "dots-ocr-mlx"
    kind = "VLM (MLX)"
    params = 3.04
    env_key = "DOTS"
    default_model = "mlx-community/dots.ocr-8bit"
    prompt = DOTS_PROMPT
    note = "layout JSON (bbox + category + text), assembled in reading order"

    def parse(self, reply: str) -> PageContent:
        return from_dots_json(reply)


class PaddleOcrVlMlx(MlxVlmBackend):
    name = "paddleocr-vl-mlx"
    kind = "VLM (MLX)"
    params = 0.96
    env_key = "PADDLEVL"
    default_model = "models/PaddleOCR-VL-1.6-8bit"
    # mlx_vlm.convert keeps some layers in bf16; 9.6 bits/weight on average
    precision = "8-bit (9.6 bpw avg)"
    prompt = PADDLEVL_PROMPT
    note = "PaddleOCR-VL-1.6, converted to 8-bit locally; single-call whole page, not the PP pipeline"


class HunyuanOcrMlx(MlxVlmBackend):
    name = "hunyuan-ocr-mlx"
    kind = "VLM (MLX)"
    # HunyuanOCR-1.5 (the repo root since 1.0 moved to v1.0/); its lm_head duplicates the
    # tied embeddings, so it is not counted
    params = 0.996
    env_key = "HUNYUAN"
    default_model = "models/HunyuanOCR-1.5-8bit"
    # mlx_vlm.convert keeps some layers in bf16; 11.9 bits/weight on average
    precision = "8-bit (11.9 bpw avg)"
    prompt = HUNYUAN_PROMPT
    gen_kwargs = {"repetition_penalty": 1.08}
    note = ("HunyuanOCR-1.5, converted to 8-bit locally (config + duplicate lm_head adapted for "
            "mlx-vlm 0.8.0); the card's Chinese doc-parse prompt + repetition_penalty 1.08")


class MinerUMlx(MlxVlmBackend):
    """MinerU2.5-Pro: two passes (layout, then per-region recognition), driven by
    opendatalab's `mineru-vl-utils` on its MLX backend rather than by one prompt."""

    name = "mineru-mlx"
    kind = "VLM (MLX)"
    params = 1.16
    env_key = "MINERU"
    default_model = "models/MinerU2.5-Pro-2605-8bit"
    # mlx_vlm.convert keeps some layers in bf16; 12.8 bits/weight on average
    precision = "8-bit (12.8 bpw avg)"
    note = "MinerU2.5-Pro-2605, converted to 8-bit locally; two-pass via mineru-vl-utils"

    def available(self) -> tuple[bool, str]:
        ok, reason = super().available()
        if not ok:
            return ok, reason
        try:
            import mineru_vl_utils  # noqa: F401
        except ImportError:
            return False, "pip install mineru-vl-utils (base package, no extra)"
        return True, ""

    def _get(self):
        if self._loaded is None:
            from mineru_vl_utils import MinerUClient

            self._loaded = MinerUClient(backend="mlx-engine", model_path=self.model_id)
        return self._loaded

    def read(self, image_path: str) -> PageContent:
        from PIL import Image

        from ..parse import from_mineru_blocks

        with Image.open(image_path) as im:
            blocks = self._get().two_step_extract(im.convert("RGB"))
        return from_mineru_blocks(blocks)
