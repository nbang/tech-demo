"""Engine registry — maps CLI keys to engine classes.

Order here is the display and default-run order: remote document VLMs first (roughly by
how specialized they are), then the local CPU engines. Instances are constructed lazily
by `get()`, so listing never imports torch, never downloads weights, and never opens a
socket.
"""

from __future__ import annotations

from .base import Backend
from .local import PpStructureV3, RapidOcr, Tesseract
from .mlx import (
    DeepSeekOcrMlx,
    DotsOcrMlx,
    GlmOcrMlx,
    HunyuanOcrMlx,
    MinerUMlx,
    PaddleOcrVlMlx,
    UnlimitedOcrMlx,
)
from .remote import (
    DeepSeekOcr,
    DotsOcr,
    GlmOcr,
    HunyuanOcr,
    MinerU,
    OlmOcr,
    PaddleOcrVl,
    Qwen3Vl,
    UnlimitedOcr,
)

_CLASSES: tuple[type[Backend], ...] = (
    DeepSeekOcr,
    UnlimitedOcr,
    GlmOcr,
    PaddleOcrVl,
    MinerU,
    DotsOcr,
    OlmOcr,
    HunyuanOcr,
    Qwen3Vl,
    # the same models in-process on Apple Silicon (mlx-vlm, 8-bit)
    UnlimitedOcrMlx,
    DeepSeekOcrMlx,
    DotsOcrMlx,
    MinerUMlx,
    HunyuanOcrMlx,
    GlmOcrMlx,
    PaddleOcrVlMlx,
    PpStructureV3,
    RapidOcr,
    Tesseract,
)

REGISTRY: dict[str, type[Backend]] = {c.name: c for c in _CLASSES}


def names() -> list[str]:
    return list(REGISTRY)


def get(name: str) -> Backend:
    try:
        return REGISTRY[name]()
    except KeyError:
        raise ValueError(f"unknown engine {name!r}; known: {', '.join(REGISTRY)}") from None


def describe() -> list[Backend]:
    """One (unloaded) instance per engine, for listings."""
    return [cls() for cls in _CLASSES]


def ready() -> list[str]:
    """Engines that could run right now — configured endpoint or installed package."""
    return [b.name for b in describe() if b.available()[0]]
