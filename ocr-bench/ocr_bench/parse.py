"""Turn whatever an engine replied into the three things we score.

Each engine answers in its own dialect: DeepSeek interleaves `<|ref|>`/`<|det|>` grounding
markup, dots.ocr returns a JSON array of layout blocks, olmOCR prepends YAML front matter,
the rest return more-or-less plain Markdown. This module funnels all of it into one shape:

    PageContent(text=<prose>, tables=[<table>…], formulas=[<latex>…], raw=<untouched>)

The part that matters for fairness: **tables and display formulas are removed from
`text`**. OmniDocBench annotates them as their own categories, so the ground-truth prose
contains neither. If we left a model's table HTML inside its prose, the text metric would
charge it for characters the reference never had — and would punish precisely the models
that did emit well-formed tables. They're scored separately, by TEDS and LaTeX similarity.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .grounding import strip_grounding
from .tables import extract_tables


@dataclass
class PageContent:
    text: str = ""
    tables: list[str] = field(default_factory=list)
    formulas: list[str] = field(default_factory=list)
    #: the untouched reply — kept for JSON/KIE scoring and for `--dump`
    raw: str = ""


# `$$…$$`, `\[…\]`, and whole-line `$…$` are display formulas (OmniDocBench's
# `equation_isolated`). Inline `$…$` inside a sentence is left in the prose, because the
# annotations keep those as text too.
_DISPLAY_TEX = re.compile(
    r"\$\$(?P<a>.+?)\$\$"
    r"|\\\[(?P<b>.+?)\\\]"
    r"|^[ \t]*\$(?P<c>[^$\n]+)\$[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
_HTML_TABLE = re.compile(r"<table\b.*?</table>", re.DOTALL | re.IGNORECASE)
_YAML_FRONT = re.compile(r"\A\s*---\s*\n.*?\n---\s*\n", re.DOTALL)
_BLANKS = re.compile(r"\n{3,}")


def _strip_tables(text: str, tables: list[str]) -> str:
    """Remove the exact table strings we extracted, leaving the prose around them."""
    for t in tables:
        text = text.replace(t, "\n")
    return _HTML_TABLE.sub("\n", text)


def _take_formulas(text: str) -> tuple[str, list[str]]:
    formulas: list[str] = []

    def swap(m: re.Match) -> str:
        formulas.append((m.group("a") or m.group("b") or m.group("c") or "").strip())
        return "\n"

    return _DISPLAY_TEX.sub(swap, text), formulas


def from_markdown(reply: str) -> PageContent:
    """The common path: a Markdown/HTML page from any of the document VLMs."""
    body = strip_grounding(reply or "")
    body = _YAML_FRONT.sub("", body)       # olmOCR's front matter isn't page content
    tables = extract_tables(body)
    body = _strip_tables(body, tables)
    body, formulas = _take_formulas(body)
    return PageContent(text=_BLANKS.sub("\n\n", body).strip(), tables=tables, formulas=formulas, raw=reply or "")


# --- dots.ocr -------------------------------------------------------------
# Its prompt asks for one JSON object per page: a list of blocks, each with a category and
# its text (tables as HTML, formulas as LaTeX, everything else as Markdown), already in
# reading order.
_DOTS_TEXT_CATS = {"Text", "Title", "Section-header", "List-item", "Caption", "Footnote"}
_DOTS_DROP_CATS = {"Page-header", "Page-footer", "Picture"}


def from_dots_json(reply: str) -> PageContent:
    blocks = _loads_list(reply)
    if blocks is None:
        return from_markdown(reply)  # it answered in prose after all — score that

    parts: list[str] = []
    tables: list[str] = []
    formulas: list[str] = []
    for b in blocks:
        if not isinstance(b, dict):
            continue
        cat = str(b.get("category", "")).strip()
        content = (b.get("text") or "").strip()
        if not content or cat in _DOTS_DROP_CATS:
            continue
        if cat == "Table":
            tables.append(content)
        elif cat == "Formula":
            formulas.append(content)
        elif cat in _DOTS_TEXT_CATS or True:  # unknown categories default to prose
            parts.append(content)
    return PageContent(text="\n\n".join(parts).strip(), tables=tables, formulas=formulas, raw=reply or "")


def _loads_list(text: str) -> list | None:
    """Pull the JSON array out of a reply that may be fenced or prose-prefixed."""
    if not text or not text.strip():
        return None
    candidates = [text]
    if m := re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL):
        candidates.insert(0, m.group(1))
    i, j = text.find("["), text.rfind("]")
    if 0 <= i < j:
        candidates.append(text[i : j + 1])
    for c in candidates:
        try:
            v = json.loads(c)
        except ValueError:
            continue
        if isinstance(v, list):
            return v
        if isinstance(v, dict):
            for key in ("blocks", "layout", "elements", "results"):
                if isinstance(v.get(key), list):
                    return v[key]
    return None


# --- Unlimited-OCR-2 -------------------------------------------------------
# One line-oriented block per layout element, already in reading order:
#   <PAGE><BLOCK>label[x0, y0, x1, y1]<FORK>text
# Labels seen: text, title<LEVELn>, header, footer, page_number, image, image_caption,
# table (HTML), equation ($$…$$), other. Multi-page runs add `cross_`/`append_` prefixes
# for blocks that continue over a page break; those are the same categories.
_UOCR_BLOCK = re.compile(r"<BLOCK>(?P<label>[^\[<]*)(?:<[^>]*>)*\[[^\]]*\]<FORK>", re.DOTALL)
_UOCR_SPECIAL = re.compile(r"<PAGE>|<｜[^｜>]*｜>")
_UOCR_DROP = {"header", "footer", "page_number", "image"}
_UOCR_FENCE = re.compile(r"^\s*(?:\$\$|\\\[)\s*(.*?)\s*(?:\$\$|\\\])\s*$", re.DOTALL)


def from_unlimited_blocks(reply: str) -> PageContent:
    body = _UOCR_SPECIAL.sub("", reply or "")
    pieces = _UOCR_BLOCK.split(body)
    if len(pieces) < 3:
        return from_markdown(reply)  # no block markup at all — score it as prose
    parts: list[str] = []
    tables: list[str] = []
    formulas: list[str] = []
    # split() with one named group → [preamble, label, text, label, text, ...]
    for label, content in zip(pieces[1::2], pieces[2::2]):
        label = re.sub(r"^(?:cross|append)_", "", label.strip().lower())
        content = content.strip()
        if not content or label in _UOCR_DROP:
            continue
        if label == "table":
            tables.extend(extract_tables(content) or [content])
        elif label == "equation":
            m = _UOCR_FENCE.match(content)
            formulas.append((m.group(1) if m else content).strip())
        else:
            parts.append(content)
    return PageContent(text="\n\n".join(parts).strip(), tables=tables, formulas=formulas, raw=reply or "")


# --- MinerU ---------------------------------------------------------------
# `mineru-vl-utils` hands back typed blocks rather than a string, so it needs its own
# assembler. Block type names come from mineru_vl_utils.structs.
_MINERU_TABLE = {"table"}
_MINERU_FORMULA = {"equation", "interline_equation", "formula"}
_MINERU_DROP = {"image", "figure", "header", "footer", "page_number", "page_footnote", "abandon"}


def from_mineru_blocks(blocks, raw: str = "") -> PageContent:
    parts: list[str] = []
    tables: list[str] = []
    formulas: list[str] = []
    for b in blocks or []:
        btype = str(getattr(b, "type", "") or "").lower()
        content = (getattr(b, "content", None) or "").strip()
        if not content or btype in _MINERU_DROP:
            continue
        if btype in _MINERU_TABLE:
            tables.append(content)
        elif btype in _MINERU_FORMULA:
            formulas.append(content)
        else:
            parts.append(content)
    text = "\n\n".join(parts).strip()
    # Blocks can still carry inline tables/formulas in their markdown; fold those out too.
    merged = from_markdown(text)
    merged.tables = tables + merged.tables
    merged.formulas = formulas + merged.formulas
    merged.raw = raw or text
    return merged


def from_lines(lines: list[str]) -> PageContent:
    """Line-level engines (RapidOCR, Tesseract): text only, no structure to speak of."""
    text = "\n".join(l.strip() for l in lines if l and l.strip())
    return PageContent(text=text.strip(), tables=[], formulas=[], raw=text)
