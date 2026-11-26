"""The four DeepSeek-OCR-2 prompt modes.

These are the *instruction* half of the prompt. Over vLLM's chat API the image is
attached separately (as an image_url part) and the model's chat template inserts the
`<image>` token itself — so, unlike the raw `model.infer()` prompts on the HF card, we
do NOT prepend `<image>\\n` here. The functional control tokens (`<|grounding|>`,
`<|ref|>…<|/ref|>`) stay, because they steer the model, not the image placement.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Mode:
    name: str
    prompt: str
    grounded: bool  # whether output carries <|ref|>/<|det|> boxes worth overlaying
    help: str


# `locate` is a template — the CLI/UI fills {query} with the text to find.
LOCATE_TEMPLATE = "<|grounding|>Locate <|ref|>{query}<|/ref|> in the image."

MODES: dict[str, Mode] = {
    "markdown": Mode(
        name="markdown",
        prompt="<|grounding|>Convert the document to markdown.",
        grounded=True,
        help="Convert a document page to layout-aware Markdown (tables, headings, reading order).",
    ),
    "free-ocr": Mode(
        name="free-ocr",
        prompt="Free OCR.",
        grounded=False,
        help="Plain text transcription, no layout — fastest, good for receipts/snippets.",
    ),
    "describe": Mode(
        name="describe",
        prompt="Describe this image in detail.",
        grounded=False,
        help="Natural-language description of the image (not transcription).",
    ),
    "locate": Mode(
        name="locate",
        prompt=LOCATE_TEMPLATE,  # requires .format(query=...)
        grounded=True,
        help="Find a phrase and return its bounding box(es). Needs --query TEXT.",
    ),
}


def build_prompt(mode: str, query: str | None = None) -> str:
    """Resolve a mode name to its final prompt string, filling {query} for `locate`."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {', '.join(MODES)}")
    if mode == "locate":
        if not query:
            raise ValueError("mode 'locate' requires a --query (the text to find)")
        return LOCATE_TEMPLATE.format(query=query)
    return MODES[mode].prompt
