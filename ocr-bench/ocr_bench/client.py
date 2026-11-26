"""One HTTP client for every remote document model in the benchmark.

All nine remote engines are served the same way — `vllm serve <model>` exposing
OpenAI-compatible `/v1/chat/completions` — so they share one client. What differs per
engine is only the *prompt* and the *endpoint*, which is exactly what makes them
comparable: same transport, same decoding parameters, same image encoding.

The image goes as a base64 `image_url` part and the instruction as the text part. vLLM
applies each model's own chat template (which places whatever image token that model
uses), so we never prepend `<image>` ourselves — that would double the token on models
whose template already inserts it.

`OcrClient` is the DeepSeek-flavoured subclass kept for the `pdf2md` pipeline and the
single-image `ocr` command, which address the model by *mode* rather than raw prompt.
"""

from __future__ import annotations

import base64
import io
import mimetypes
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from .config import Settings, settings
from .modes import build_prompt


def data_uri(image: str | Path | Image.Image) -> str:
    """Encode an image (path or PIL image) as a base64 data: URI for the chat API."""
    if isinstance(image, Image.Image):
        buf = io.BytesIO()
        image.convert("RGB").save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    path = Path(image)
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {path}")
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    data = base64.b64encode(path.read_bytes()).decode()
    return f"data:{mime};base64,{data}"


class VlmClient:
    """Thin wrapper over one OpenAI-compatible chat endpoint. One method: `complete`."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        extra_body: dict[str, Any] | None = None,
        image_first: bool = False,
    ):
        if not base_url:
            raise ValueError("base_url is empty — the engine's *_BASE_URL is not configured")
        self.base_url = base_url
        self.model = model
        self.temperature = settings.temperature if temperature is None else temperature
        self.max_tokens = settings.max_tokens if max_tokens is None else max_tokens
        # Engine-specific sampling that isn't part of the OpenAI schema (vLLM accepts
        # `repetition_penalty`, `top_k`, … as extra top-level fields).
        self.extra_body = dict(extra_body or {})
        # Most templates don't care, but a model whose card sends the image part *before*
        # the text part (Unlimited-OCR-2) gets exactly that order.
        self.image_first = image_first
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        self._http = httpx.Client(
            base_url=base_url,
            headers=headers,
            timeout=settings.timeout if timeout is None else timeout,
        )

    def __enter__(self) -> "VlmClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def complete(self, image: str | Path | Image.Image, prompt: str) -> str:
        """Send one image + one instruction; return the raw model text."""
        parts: list[dict[str, Any]] = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_uri(image)}},
        ]
        if self.image_first:
            parts.reverse()
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "user", "content": parts}],
            **self.extra_body,
        }
        try:
            resp = self._http.post("/chat/completions", json=payload)
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            body = e.response.text[:500]
            raise RuntimeError(f"{self.model} returned {e.response.status_code}: {body}") from e
        except httpx.RequestError as e:
            raise RuntimeError(
                f"cannot reach {self.base_url} ({e}). Is the server for {self.model} running?"
            ) from e

        # Past this point the server answered 200 with something we can't read — a gateway
        # HTML error page, say. It must still surface as RuntimeError, because the bench
        # catches that per page: one bad reply costs one page, not the whole run.
        data: Any = None
        try:
            data = resp.json()
            return data["choices"][0]["message"]["content"] or ""
        except ValueError as e:  # includes json.JSONDecodeError
            raise RuntimeError(f"{self.model} returned 200 but the body is not JSON: {resp.text[:200]!r}") from e
        except (KeyError, IndexError, TypeError) as e:
            raise RuntimeError(f"unexpected response shape from {self.model}: {str(data)[:300]}") from e


class OcrClient(VlmClient):
    """DeepSeek-OCR client addressed by *mode* — used by `pdf2md` and the `ocr` command."""

    def __init__(self, cfg: Settings = settings):
        ep = cfg.endpoint("deepseek-ocr")
        super().__init__(
            base_url=ep.base_url or "http://localhost:8000/v1",
            model=ep.model,
            api_key=cfg.api_key,
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
            timeout=cfg.timeout,
        )
        self.cfg = cfg

    def run(self, image: str | Path | Image.Image, mode: str, query: str | None = None) -> str:
        """Run one OCR mode against one image; return the raw model text.

        For `markdown`/`locate` the text still carries `<|ref|>`/`<|det|>` grounding
        markup — parse it with `grounding.parse_grounding` if you want boxes.
        """
        return self.complete(image, build_prompt(mode, query))
