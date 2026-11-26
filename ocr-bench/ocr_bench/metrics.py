"""Scoring: normalization, then the four metrics OmniDocBench reports, plus KIE accuracy.

Comparing OCR output to ground truth is mostly a normalization problem. Two engines can
read a page identically and still differ by thousands of characters because one wrapped
headings in `##`, one wrote full-width punctuation, and one put spaces between Chinese
characters. So reference and hypothesis go through the *same* normalizer before any
distance is computed:

  * Markdown decoration is stripped (`#`, `**`, `_`, list bullets, link/image syntax,
    code fences) — we're scoring what the page says, not how it was marked up.
  * Unicode is NFKC-folded and quotes/dashes unified, so “smart” punctuation matches.
  * Whitespace collapses; spaces *between CJK characters* are deleted, because Chinese
    isn't space-delimited and whether a model inserts them is not a reading error.
  * Case is folded — a model that lowercases a heading hasn't misread it.

The metrics, and which direction is good:

  | metric          | what it measures                          | good |
  |-----------------|-------------------------------------------|------|
  | `text_ned`      | normalized edit distance on the prose     | 0.0  |
  | `table_teds`    | tree-edit similarity of tables            | 1.0  |
  | `formula_sim`   | 1 − edit distance on display LaTeX        | 1.0  |
  | `order_error`   | Kendall-tau distance of reading order     | 0.0  |
  | `json_accuracy` | leaf-level agreement of extracted JSON    | 1.0  |

**Two deliberate deviations from official OmniDocBench**, both because the official
harness needs per-block bounding boxes that a plain markdown reply doesn't carry:

1. *Formulas* are scored with edit distance on normalized LaTeX, not with CDM (which
   renders both formulas and compares them visually). Edit distance is harsher on
   LaTeX that renders identically but is written differently (`\\dfrac` vs `\\frac` is
   normalized away; `x^{2}` vs `x^2` is not).
2. *Tables and formulas* are matched to ground truth by best-similarity assignment
   rather than by box overlap, and *reading order* is a Kendall-tau proxy over where
   each ground-truth block turns up in the output.

So treat these numbers as a like-for-like comparison *between the engines run here*, not
as reproductions of published leaderboard scores.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from .tables import teds

# ---------------------------------------------------------------------------
# normalization
# ---------------------------------------------------------------------------
_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff"
_CJK_GAP = re.compile(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])")
_WS = re.compile(r"\s+")

_MD_PATTERNS = (
    (re.compile(r"```.*?```", re.DOTALL), " "),          # fenced code
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), " "),          # images
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),       # links → their text
    (re.compile(r"<[^>]+>"), " "),                       # any HTML tag
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE), ""),  # ATX headings
    (re.compile(r"^\s{0,3}>\s?", re.MULTILINE), ""),     # block quotes
    (re.compile(r"^\s*[-*+]\s+", re.MULTILINE), ""),     # bullets
    (re.compile(r"^\s*\d+[.)]\s+", re.MULTILINE), ""),   # ordered list markers
    (re.compile(r"^\s*\|?[\s:\-|]{4,}\|?\s*$", re.MULTILINE), ""),  # table rules
    (re.compile(r"[*_`~]+"), ""),                        # emphasis / code spans
    (re.compile(r"^\s*-{3,}\s*$", re.MULTILINE), ""),     # thematic breaks
)

# Punctuation that differs only by locale or typography.
_PUNCT_MAP = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\uff0c": ",", "\u3002": ".", "\uff1a": ":", "\uff1b": ";",
    "\uff01": "!", "\uff1f": "?", "\uff08": "(", "\uff09": ")",
    "\u3001": ",", "\u00a0": " ",
})


def normalize(text: str, strip_markdown: bool = True) -> str:
    """The one normalizer, applied identically to reference and hypothesis."""
    text = unicodedata.normalize("NFKC", text or "")
    if strip_markdown:
        for pat, repl in _MD_PATTERNS:
            text = pat.sub(repl, text)
    text = text.translate(_PUNCT_MAP).lower()
    text = _WS.sub(" ", text)
    text = _CJK_GAP.sub("", text)
    return text.strip()


# LaTeX that renders the same but is written differently. Normalizing these keeps the
# formula metric measuring recognition rather than macro preference.
_TEX_SUBS = (
    (re.compile(r"\\(?:dfrac|tfrac|cfrac)\b"), r"\\frac"),
    (re.compile(r"\\(?:left|right|big|Big|bigg|Bigg|;|,|!|:|\s)(?=[^a-zA-Z]|$)"), ""),
    (re.compile(r"\\(?:displaystyle|textstyle|nonumber|limits)\b"), ""),
    (re.compile(r"\\begin\{(?:aligned|align\*?|array|matrix|split|gathered)\}"), ""),
    (re.compile(r"\\end\{(?:aligned|align\*?|array|matrix|split|gathered)\}"), ""),
    (re.compile(r"\{([a-zA-Z0-9])\}"), r"\1"),   # x^{2} → x^2
)


def normalize_latex(tex: str) -> str:
    """Fold away formatting-only LaTeX differences, then drop all whitespace."""
    tex = unicodedata.normalize("NFKC", tex or "").strip()
    tex = re.sub(r"^\$+|\$+$", "", tex).strip()             # $…$, $$…$$ delimiters
    tex = re.sub(r"^\\[\[(]|\\[\])]$", "", tex).strip()     # \[…\] and \(…\)
    for pat, repl in _TEX_SUBS:
        tex = pat.sub(repl, tex)
    return re.sub(r"\s+", "", tex).lower()


# ---------------------------------------------------------------------------
# individual metrics
# ---------------------------------------------------------------------------
def text_ned(reference: str, hypothesis: str) -> float:
    """Normalized edit distance on the page's prose. 0.0 = character-perfect."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return float("nan")
    if not hyp:
        return 1.0
    return Levenshtein.normalized_distance(ref, hyp)


def _greedy_match(refs: list[str], preds: list[str], score_fn) -> list[float]:
    """Score each reference against its best unused prediction.

    Order-pairing would punish a model that missed the first of three tables but read the
    other two perfectly. Matching each reference to whichever prediction fits it best
    (each prediction used at most once) measures what we actually care about: did this
    table get read. References with nothing left to match score 0.
    """
    available = list(range(len(preds)))
    out: list[float] = []
    for ref in refs:
        best, best_i = 0.0, None
        for i in available:
            s = score_fn(ref, preds[i])
            if s == s and s > best:  # s == s filters NaN
                best, best_i = s, i
        if best_i is not None:
            available.remove(best_i)
        out.append(best)
    return out


def table_teds(ref_tables: list[str], pred_tables: list[str]) -> float:
    """Mean TEDS over the ground-truth tables on the page. 1.0 = every table perfect."""
    if not ref_tables:
        return float("nan")
    scores = _greedy_match(ref_tables, pred_tables, teds)
    return sum(scores) / len(scores)


def _formula_sim(ref: str, pred: str) -> float:
    r, p = normalize_latex(ref), normalize_latex(pred)
    if not r:
        return float("nan")
    if not p:
        return 0.0
    return 1.0 - Levenshtein.normalized_distance(r, p)


def formula_sim(ref_formulas: list[str], pred_formulas: list[str]) -> float:
    """Mean LaTeX similarity over the page's display formulas. 1.0 = perfect."""
    if not ref_formulas:
        return float("nan")
    scores = _greedy_match(ref_formulas, pred_formulas, _formula_sim)
    return sum(scores) / len(scores)


# Tuned so that replaying the ground truth as the prediction scores exactly 0.0 on the
# annotated pages: looser thresholds let short or repeated blocks fuzzy-match an earlier
# position and invent discordant pairs, putting a noise floor under a perfect reading.
_MIN_ANCHOR = 16     # blocks shorter than this are too ambiguous to locate
_MATCH_FLOOR = 90.0  # partial-ratio score below which we treat a block as "not found"


def order_error(ref_blocks: list[str], hypothesis: str) -> float:
    """Kendall-tau distance between annotated reading order and output order.

    For each ground-truth block we find where it best aligns in the model's output; the
    resulting positions should increase monotonically. The fraction of block *pairs* that
    come out in the wrong relative order is the error — 0.0 means the model read the page
    in the annotated order, 0.5 is what shuffling would give you.

    Blocks the model didn't produce at all are skipped: failing to read a block is a text
    error, already counted by `text_ned`, and shouldn't be charged twice as disorder.
    """
    hyp = normalize(hypothesis)
    if not hyp:
        return float("nan")
    positions: list[int] = []
    for block in ref_blocks:
        b = normalize(block)
        if len(b) < _MIN_ANCHOR:
            continue
        al = fuzz.partial_ratio_alignment(b, hyp)
        if al is None or al.score < _MATCH_FLOOR:
            continue
        positions.append(al.dest_start)
    if len(positions) < 2:
        return float("nan")
    discordant = sum(
        1
        for i in range(len(positions))
        for j in range(i + 1, len(positions))
        if positions[j] < positions[i]
    )
    total = len(positions) * (len(positions) - 1) / 2
    return discordant / total


# ---------------------------------------------------------------------------
# structured extraction (omniai dataset)
# ---------------------------------------------------------------------------
def _flatten(obj, prefix: str = "") -> dict[str, str]:
    """key-path → scalar, so two JSON documents can be compared leaf by leaf."""
    out: dict[str, str] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out.update(_flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = _scalar(obj)
    return out


def _scalar(v) -> str:
    if isinstance(v, bool) or v is None:
        return str(v).lower()
    if isinstance(v, (int, float)):
        # 2 and 2.0 are the same answer
        return f"{float(v):g}"
    return _WS.sub(" ", str(v)).strip().lower()


def json_accuracy(expected: str, predicted: str) -> float:
    """Fraction of expected JSON leaves the model got right. NaN if output isn't JSON."""
    exp = _loads(expected)
    if exp is None:
        return float("nan")
    got = _loads(predicted)
    if got is None:
        return 0.0  # asked for JSON, didn't produce parseable JSON
    e, g = _flatten(exp), _flatten(got)
    if not e:
        return float("nan")
    return sum(1 for k, v in e.items() if g.get(k) == v) / len(e)


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def _loads(text: str):
    """Parse JSON that may arrive fenced, prefixed with prose, or double-encoded."""
    if not isinstance(text, str) or not text.strip():
        return None
    candidates = [text]
    if m := _FENCE.search(text):
        candidates.insert(0, m.group(1))
    # the outermost {...} or [...] in the reply
    for open_c, close_c in (("{", "}"), ("[", "]")):
        i, j = text.find(open_c), text.rfind(close_c)
        if 0 <= i < j:
            candidates.append(text[i : j + 1])
    for c in candidates:
        try:
            v = json.loads(c)
        except ValueError:
            continue
        if isinstance(v, str):        # double-encoded JSON
            try:
                v = json.loads(v)
            except ValueError:
                pass
        if isinstance(v, (dict, list)):
            return v
    return None


# ---------------------------------------------------------------------------
# one page's full score card
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PageScore:
    text_ned: float = float("nan")
    table_teds: float = float("nan")
    formula_sim: float = float("nan")
    order_error: float = float("nan")
    json_accuracy: float = float("nan")

    @property
    def overall(self) -> float:
        """OmniDocBench-style aggregate of the three content axes, 0–100, higher better.

        Averaged only over the axes this page actually has, so a page with no tables
        isn't scored as though the engine failed at tables.
        """
        parts = [
            1.0 - self.text_ned if self.text_ned == self.text_ned else None,
            self.table_teds if self.table_teds == self.table_teds else None,
            self.formula_sim if self.formula_sim == self.formula_sim else None,
        ]
        present = [p for p in parts if p is not None]
        return 100.0 * sum(present) / len(present) if present else float("nan")


def score_page(sample, parsed, structured: bool = True, kie_reply: str | None = None) -> PageScore:
    """Score one parsed model output against one ground-truth `Sample`.

    `structured=False` marks an engine that cannot express tables or formulas at all
    (line-level OCR). Those axes then come back as NaN — "not applicable" — instead of
    0.0, which would misreport a capability it never claimed as a failed attempt.

    `kie_reply` is the answer to the *separate* schema-driven extraction call, passed in
    only when the engine supports one and the dataset ships a schema.
    """
    return PageScore(
        text_ned=text_ned(sample.text, parsed.text),
        table_teds=table_teds(sample.tables, parsed.tables) if structured else float("nan"),
        formula_sim=formula_sim(sample.formulas, parsed.formulas) if structured else float("nan"),
        order_error=order_error(sample.blocks, parsed.text),
        json_accuracy=(
            json_accuracy(sample.json_output, kie_reply)
            if (kie_reply is not None and sample.json_output)
            else float("nan")
        ),
    )
