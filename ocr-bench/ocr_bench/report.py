"""Render a `BenchResult` as Markdown tables, and dump the raw rows as CSV.

The leaderboard is sorted by `overall`, but the per-axis columns are the interesting part:
an engine can win on text and lose badly on tables, and that difference is usually what
decides which one belongs in your pipeline. The breakdowns underneath ask the question a
single average can't — *which documents* does each engine struggle with.

Cells an engine couldn't produce render as `—` with a reason, never as `0`. A line-level
OCR engine that has no concept of a table did not score zero on tables; it has no score.
"""

from __future__ import annotations

import csv
from pathlib import Path

from .bench import BenchResult, EngineResult

CSV_COLUMNS = [
    "engine", "location", "dataset", "sample_id", "doc_type", "language",
    "seconds", "text_ned", "table_teds", "formula_sim", "order_error",
    "json_accuracy", "overall", "error", "kie_error",
]


def _n(x: float, places: int = 3) -> str:
    return "" if x != x else f"{round(x, places)}"


def write_csv(result: BenchResult, path: str | Path) -> Path:
    """One row per (engine, page) — flat, sortable, spreadsheet-friendly."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for e in result.engines:
            for p in e.pages:
                w.writerow({
                    "engine": e.engine,
                    "location": e.location,
                    "dataset": result.dataset,
                    "sample_id": p.sample_id,
                    "doc_type": p.doc_type,
                    "language": p.language,
                    "seconds": _n(p.seconds),
                    "text_ned": _n(p.text_ned, 4),
                    "table_teds": _n(p.table_teds, 4),
                    "formula_sim": _n(p.formula_sim, 4),
                    "order_error": _n(p.order_error, 4),
                    "json_accuracy": _n(p.json_accuracy, 4),
                    "overall": _n(p.overall, 2),
                    "error": p.error,
                    "kie_error": p.kie_error,
                })
    return path


def _num(x: float, places: int = 3) -> str:
    return "—" if x != x else f"{x:.{places}f}"


def _score(x: float) -> str:
    return "—" if x != x else f"**{x:.1f}**"


def _ran(e: EngineResult) -> bool:
    return e.n_ok > 0


# Size classes by parameter count — XS is under 1B, S is up to 3B.
_SIZE_CLASSES = ((0.1, "XXS"), (1.0, "XS"), (3.0, "S"), (10.0, "M"), (float("inf"), "L"))
_LANG_NAMES = {"english": "EN", "simplified_chinese": "ZH", "en_ch_mixed": "EN+ZH",
               "traditional_chinese": "ZH-TW", "vietnamese": "VI"}
BASELINE = "tesseract"


def size_class(params: float | None) -> str:
    if params is None:
        return "classic"
    for limit, label in _SIZE_CLASSES:
        if params < limit or (label == "S" and params <= limit):
            return label
    return "L"


def _text_acc(e: EngineResult, lang: str) -> float:
    """Character accuracy, 100 × (1 − text NED), over this engine's pages in `lang`."""
    vals = [p.text_ned for p in e.pages if p.ok and p.language == lang and p.text_ned == p.text_ned]
    return 100 * (1 - sum(vals) / len(vals)) if vals else float("nan")


def _summary(result: BenchResult) -> list[str]:
    runnable = [e for e in result.engines if _ran(e)]
    if not runnable:
        return []
    langs = sorted({p.language for e in runnable for p in e.pages if p.ok and p.language},
                   key=lambda l: list(_LANG_NAMES).index(l) if l in _LANG_NAMES else 99)
    base = next((e for e in runnable if e.engine == BASELINE), None)
    base_overall = base.mean("overall") if base else float("nan")
    head = ["engine", "size", "params", "precision", "s/page"]
    head += [f"{_LANG_NAMES.get(l, l)} text acc % ↑" for l in langs]
    head += ["overall ↑"] + ([f"vs {BASELINE}"] if base else [])
    out = ["| " + " | ".join(head) + " |", "|---" * len(head) + "|"]
    for e in sorted(runnable, key=lambda e: -(e.mean("overall") if e.mean("overall") == e.mean("overall") else -1e9)):
        params = "—" if e.params is None else (f"{e.params * 1000:.0f}M" if e.params < 1 else f"{e.params:.2f}B")
        row = [f"`{e.engine}`" + (" (baseline)" if e is base else ""), size_class(e.params), params,
               e.precision or "—", _num(e.mean("seconds"), 2)]
        row += [_num(_text_acc(e, l), 1) for l in langs]
        ov = e.mean("overall")
        row.append(_score(ov))
        if base:
            row.append("—" if e is base or ov != ov else f"{ov - base_overall:+.1f}")
        out.append("| " + " | ".join(row) + " |")
    out.append("")
    out.append("Size: XXS < 0.1B · XS < 1B · S 1–3B · M 3–10B · L > 10B parameters. "
               "Text accuracy is 100 × (1 − normalized edit distance) over the page's prose, "
               "tables and formulas excluded.\n")
    return out


def _leaderboard(result: BenchResult) -> list[str]:
    out = [
        "| engine | where | overall ↑ | text NED ↓ | table TEDS ↑ | formula ↑ | order err ↓ | s/page | errors |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    ranked = sorted(
        result.engines,
        key=lambda e: (not _ran(e), -(e.mean("overall") if e.mean("overall") == e.mean("overall") else -1e9)),
    )
    for e in ranked:
        if not _ran(e):
            why = e.reason or e.error_sample or "no pages scored"
            out.append(f"| `{e.engine}` | {e.location} | — | — | — | — | — | — | _{why}_ |")
            continue
        out.append(
            f"| `{e.engine}` | {e.location} | {_score(e.mean('overall'))} | "
            f"{_num(e.mean('text_ned'))} | {_num(e.mean('table_teds'))} | "
            f"{_num(e.mean('formula_sim'))} | {_num(e.mean('order_error'))} | "
            f"{_num(e.mean('seconds'), 2)} | {e.n_err or ''} |"
        )
    return out


def _breakdown(result: BenchResult, attr: str, title: str) -> list[str]:
    """Per-engine `overall` split by a page attribute (document type / language)."""
    keys = sorted({getattr(p, attr) for e in result.engines for p in e.pages if p.ok})
    runnable = [e for e in result.engines if _ran(e)]
    if len(keys) < 2 or not runnable:
        return []

    out = [f"### {title}\n", "| engine | " + " | ".join(keys) + " |",
           "|---" * (len(keys) + 1) + "|"]
    for e in sorted(runnable, key=lambda e: -e.mean("overall")):
        cells = []
        for k in keys:
            vals = [p.overall for p in e.pages if p.ok and getattr(p, attr) == k and p.overall == p.overall]
            cells.append(f"{sum(vals) / len(vals):.1f}" if vals else "—")
        out.append(f"| `{e.engine}` | " + " | ".join(cells) + " |")
    out.append("")
    return out


def _kie(result: BenchResult) -> list[str]:
    """Structured-extraction accuracy — only the omniai set carries JSON ground truth."""
    scored = [e for e in result.engines if e.mean("json_accuracy") == e.mean("json_accuracy")]
    if not scored:
        return []
    out = [
        "### Structured extraction (JSON leaf accuracy)\n",
        "How much of the expected JSON each engine's reply actually contained. This asks a "
        "different question from transcription: a page can be read perfectly and still fail "
        "to yield the fields you wanted.\n",
        "| engine | JSON accuracy ↑ |",
        "|---|---|",
    ]
    for e in sorted(scored, key=lambda e: -e.mean("json_accuracy")):
        out.append(f"| `{e.engine}` | {_num(e.mean('json_accuracy'))} |")
    out.append("")
    return out


def render(result: BenchResult) -> str:
    slice_bits = [f"{result.limit} pages", result.dataset]
    if result.subset and result.dataset == "omnidocbench":
        slice_bits.append(f"subset {result.subset}")
    if result.lang:
        slice_bits.append(f"lang {result.lang}")

    out = [f"# OCR benchmark — {', '.join(slice_bits)}\n"]
    out.append(
        "`overall` = mean of (1 − text NED), table TEDS and formula similarity over the axes "
        "each page actually has, ×100 — higher is better. Arrows mark direction: **↑** higher "
        "is better, **↓** lower is better.\n"
    )
    summary = _summary(result)
    if summary:
        out.append("## Summary\n")
        out.extend(summary)
    out.append("## Leaderboard\n")
    out.extend(_leaderboard(result))
    out.append("")

    out.append("## Breakdowns\n")
    body = _breakdown(result, "doc_type", "By document type (overall)")
    body += _breakdown(result, "language", "By language (overall)")
    if body:
        out.extend(body)
    else:
        out.append("_Not enough variety in this slice to break down._\n")

    out.extend(_kie(result))

    notes = [e for e in result.engines if e.note and _ran(e)]
    if notes:
        out.append("## Engine notes\n")
        for e in notes:
            out.append(f"- `{e.engine}` — {e.note}")
        out.append("")

    skipped = [e for e in result.engines if not _ran(e)]
    if skipped:
        out.append("## Not run\n")
        for e in skipped:
            out.append(f"- `{e.engine}` — {e.reason or e.error_sample or 'no pages scored'}")
        out.append("")

    if result.workers > 1 and any(e.location == "remote" and _ran(e) for e in result.engines):
        out.append(
            f"> Latency was measured with **{result.workers} concurrent requests** per remote "
            "engine, so `s/page` includes server-side queueing. Re-run with `--workers 1` for "
            "clean per-page latency. Local engines always run one page at a time.\n"
        )
    out.append(
        "> Scores are comparable **between the engines run here**, not with published "
        "leaderboard numbers: formulas are scored by LaTeX edit distance rather than CDM, "
        "tables and formulas are matched by best similarity rather than box overlap, and "
        "every model is given one whole page per call. See "
        "[metrics.py](ocr_bench/metrics.py) and [backends/remote.py](ocr_bench/backends/remote.py).\n"
    )
    return "\n".join(out)
