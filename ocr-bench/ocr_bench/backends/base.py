"""The contract every OCR engine in the benchmark implements.

An engine turns a page image into a `PageContent` — prose, tables, formulas. Nothing
else. How it gets there (a remote 3B vision-LM, a local ONNX detector, a 40-year-old
C++ binary) is the engine's business.

Two design rules make the listing honest:

* Nothing loads at import time. `ocr-bench engines` lists every engine and whether it
  could run *right now* without importing torch or opening a socket, so the listing is
  instant and never fails because an optional dependency is missing.
* `available()` returns a *reason*, not just a boolean. "no endpoint configured" and
  "package not installed" are different problems for the user, and the report prints
  whichever applies instead of silently showing a zero.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..parse import PageContent


class Backend(ABC):
    #: stable key used on the CLI (`--engines deepseek-ocr,...`)
    name: str = ""
    #: "remote" (needs a served endpoint) or "local" (runs on this machine)
    location: str = "local"
    #: rough parameter count / kind, for the listing
    kind: str = ""
    #: one-line caveat carried into listings and reports
    note: str = ""
    #: parameter count in billions (None for classic, non-neural engines)
    params: float | None = None
    #: weight precision as run here ("8-bit", "bf16", "fp32 ONNX", ...)
    precision: str = ""
    #: whether this engine can express tables and formulas at all. Line-level OCR can't,
    #: so those axes are scored as "not applicable" for it rather than as a failure —
    #: 0.0 would claim it tried to read the table and got it wrong.
    structured: bool = True

    def available(self) -> tuple[bool, str]:
        """(can_run, reason). Default: always; override for deps/endpoints."""
        return True, ""

    def warmup(self, image_path: str) -> None:
        """Optional untimed first call — model load, JIT, weight download."""
        self.read(image_path)

    @abstractmethod
    def read(self, image_path: str) -> PageContent:
        """Read one page image and return its parsed content."""

    def kie(self, image_path: str, json_schema: str) -> str | None:
        """Extract structured fields against a JSON schema, or None if unsupported.

        This is a genuinely different task from transcription — the engine is handed a
        schema and asked for conforming JSON — so it is a separate call, scored only on
        datasets that ship schemas. Engines that can't do it return None and are marked
        n/a, rather than being scored 0 for a question they were never asked.
        """
        return None

    def close(self) -> None:
        """Release sockets / unload weights. Called once when the engine is done."""
