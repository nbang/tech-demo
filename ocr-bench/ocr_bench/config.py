"""Environment-driven settings for the benchmark and the engines it drives.

Two kinds of configuration live here:

* **Bench-wide** knobs — where sample data is cached, how many pages to score, how many
  requests to keep in flight, decoding defaults. One set, shared by every engine, so a
  comparison isn't accidentally measuring two different `max_tokens`.
* **Per-engine endpoints** — each remote document-VLM is a separate `vllm serve` process
  on a separate port, so each gets its own `*_BASE_URL` / `*_MODEL` pair. An engine whose
  base URL is unset reports itself unavailable instead of failing mid-run.

Every variable is prefixed `OCRB_`. The DeepSeek pair also accepts the older
`DEEPSEEK_OCR_*` names, so a `.env` written for the previous version of this project
keeps working.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_HERE = Path(__file__).resolve().parent.parent


def _norm_base_url(url: str) -> str:
    """OpenAI-compatible routes live under /v1; accept a URL with or without it."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if not url.endswith("/v1"):
        url += "/v1"
    return url


def _env(*names: str, default: str = "") -> str:
    """First set variable among `names` — lets old names keep working as aliases."""
    for n in names:
        v = os.getenv(n)
        if v is not None and v.strip():
            return v.strip()
    return default


@dataclass(frozen=True)
class Endpoint:
    """One OpenAI-compatible server hosting one document model."""

    base_url: str
    model: str

    @property
    def configured(self) -> bool:
        return bool(self.base_url)


def _endpoint(env_key: str, default_model: str, *aliases: str) -> Endpoint:
    return Endpoint(
        base_url=_norm_base_url(_env(f"OCRB_{env_key}_BASE_URL", *[f"{a}_BASE_URL" for a in aliases])),
        model=_env(f"OCRB_{env_key}_MODEL", *[f"{a}_MODEL" for a in aliases], default=default_model),
    )


def _endpoints() -> dict[str, Endpoint]:
    return {
        "deepseek-ocr": _endpoint("DEEPSEEK", "deepseek-ai/DeepSeek-OCR-2", "DEEPSEEK_OCR"),
        "glm-ocr": _endpoint("GLM", "zai-org/GLM-OCR"),
        "paddleocr-vl": _endpoint("PADDLEVL", "PaddlePaddle/PaddleOCR-VL-1.6"),
        "mineru": _endpoint("MINERU", "opendatalab/MinerU2.5-2509-1.2B"),
        "dots-ocr": _endpoint("DOTS", "model"),
        "olmocr": _endpoint("OLMOCR", "allenai/olmOCR-2-7B-1025"),
        "hunyuan-ocr": _endpoint("HUNYUAN", "tencent/HunyuanOCR"),
        "qwen3-vl": _endpoint("QWENVL", "Qwen/Qwen3-VL-8B-Instruct"),
        # Served by Baidu's patched SGLang with --served-model-name Unlimited-OCR-2.
        "unlimited-ocr": _endpoint("UNLIMITED", "Unlimited-OCR-2"),
    }


@dataclass(frozen=True)
class Settings:
    # ---- bench-wide ----
    data_dir: Path = Path(_env("OCRB_DATA_DIR", default=str(_HERE / "data")))
    limit: int = int(_env("OCRB_LIMIT", default="20"))
    workers: int = int(_env("OCRB_WORKERS", default="4"))
    http_timeout: float = float(_env("OCRB_HTTP_TIMEOUT", default="120"))

    # ---- decoding, shared by every remote engine so the comparison stays fair ----
    temperature: float = float(_env("OCRB_TEMPERATURE", "DEEPSEEK_OCR_TEMPERATURE", default="0.0"))
    max_tokens: int = int(_env("OCRB_MAX_TOKENS", "DEEPSEEK_OCR_MAX_TOKENS", default="8192"))
    timeout: float = float(_env("OCRB_TIMEOUT", "DEEPSEEK_OCR_TIMEOUT", default="300"))

    # ---- pdf2md (the secondary PDF pipeline, not the benchmark) ----
    pdf_dpi: int = int(_env("OCRB_PDF_DPI", "DEEPSEEK_OCR_PDF_DPI", default="200"))
    pdf_workers: int = int(_env("OCRB_PDF_WORKERS", "DEEPSEEK_OCR_PDF_WORKERS", default="4"))

    # ---- one endpoint per remote engine ----
    api_key: str = _env("OCRB_API_KEY", "DEEPSEEK_OCR_API_KEY")
    endpoints: dict = field(default_factory=_endpoints)

    # Unlimited-OCR-2's anti-loop n-gram processor, serialized by SGLang's
    # `DeepseekOCRNoRepeatNGramLogitProcessor.to_str()`. Only importable where the patched
    # SGLang is installed, so it is generated on the GPU box and pasted here. Empty = the
    # engine runs without it (and says so in its note).
    unlimited_ngram_processor: str = _env("OCRB_UNLIMITED_NGRAM_PROCESSOR")


    def endpoint(self, name: str) -> Endpoint:
        return self.endpoints.get(name, Endpoint("", ""))


settings = Settings()
