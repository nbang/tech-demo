"""The two page sets the benchmark scores against, and how they're cached.

**`omnidocbench`** — [OmniDocBench](https://huggingface.co/datasets/opendatalab/OmniDocBench)
(CVPR 2025), the set nearly every published document-parsing number is quoted against.
981+ real pages — books, newspapers, exam papers, slides, handwritten notes, academic
papers — each with human annotations per layout block: text, table HTML, formula LaTeX,
and a reading-order index. We fetch the ground-truth file once (~42 MB) and then only
the page images we actually sample, so a 20-page run downloads 20 images, not a corpus.

**`omniai`** — [getomni-ai/ocr-benchmark](https://huggingface.co/datasets/getomni-ai/ocr-benchmark),
pulled through the HuggingFace dataset-viewer `/first-rows` endpoint (same trick
`stt-bench` uses: each row arrives as its own small file, no shard download). 23 pages,
and unlike OmniDocBench it ships a **JSON schema plus the expected JSON** per page — so
it can score structured extraction (KIE), not just transcription.

Sampling is deterministic: pages are ordered by a stable hash of their id and then taken
round-robin across document types, so `-n 20` gives the same twenty pages every run and
spreads them over books/newspapers/slides/… instead of returning twenty pages of one
book. Re-running with a bigger `-n` keeps the earlier pages and adds to them.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from .config import settings
from .parse import from_markdown

DATASETS = ("omnidocbench", "omniai")

# ---------------------------------------------------------------------------
# OmniDocBench annotation vocabulary.
#
# Which categories count as prose, which are tables, which are formulas — and which are
# dropped before scoring. The dropped set matters for fairness: every engine is prompted
# to skip running heads and page numbers, so leaving them in the reference would punish
# whichever model obeyed the instruction.
# ---------------------------------------------------------------------------
TEXT_CATEGORIES = frozenset({
    "title", "text_block", "code_txt", "code_txt_caption", "reference", "list_group",
    "figure_caption", "figure_footnote", "table_caption", "table_footnote",
    "equation_caption", "equation_explanation", "equation_semantic", "page_footnote",
})
TABLE_CATEGORIES = frozenset({"table"})
FORMULA_CATEGORIES = frozenset({"equation_isolated"})
# Running heads/feet, page numbers, figure pixels, and regions the annotators masked as
# unreadable. `figure` carries no transcribable text; `*_mask` marks content deliberately
# excluded from the benchmark.
DROP_CATEGORIES = frozenset({"abandon", "header", "footer", "page_number", "figure"})

OMNIDOC_REPO = "opendatalab/OmniDocBench"
OMNIDOC_GT_URL = f"https://huggingface.co/datasets/{OMNIDOC_REPO}/resolve/main/OmniDocBench.json"
OMNIDOC_IMG_URL = f"https://huggingface.co/datasets/{OMNIDOC_REPO}/resolve/main/images/"
VIEWER = "https://datasets-server.huggingface.co/first-rows"

# `--lang` accepts short codes; OmniDocBench spells them out.
LANG_ALIASES = {
    "en": "english",
    "zh": "simplified_chinese",
    "zh-tw": "traditional_chinese",
    "mixed": "en_ch_mixed",
}


@dataclass
class Sample:
    """One page: the image to read, plus what a perfect reading of it looks like."""

    id: str
    dataset: str
    image_path: str
    #: reading-order concatenation of every text block — the text metric's reference
    text: str = ""
    #: the same blocks kept separate, for the reading-order metric
    blocks: list[str] = field(default_factory=list)
    #: ground-truth tables as HTML, in reading order
    tables: list[str] = field(default_factory=list)
    #: ground-truth display formulas as LaTeX, in reading order
    formulas: list[str] = field(default_factory=list)
    #: omniai only — a JSON schema and the JSON a correct extraction returns
    json_schema: str = ""
    json_output: str = ""
    #: slicing attributes for the report
    language: str = "unknown"
    doc_type: str = "unknown"
    layout: str = "unknown"


def _stable_order(key: str) -> str:
    """Deterministic pseudo-random sort key — same sample set on every machine."""
    return hashlib.sha256(key.encode()).hexdigest()


def _round_robin(groups: dict[str, list[Sample]], limit: int) -> list[Sample]:
    """Take from each document type in turn, so a small -n still spans the corpus."""
    for g in groups.values():
        g.sort(key=lambda s: _stable_order(s.id))
    out: list[Sample] = []
    i = 0
    while len(out) < limit:
        added = False
        for name in sorted(groups):
            bucket = groups[name]
            if i < len(bucket):
                out.append(bucket[i])
                added = True
                if len(out) == limit:
                    return out
        if not added:  # every bucket exhausted
            break
        i += 1
    return out


def _manifest_path(data_dir: Path, dataset: str) -> Path:
    return data_dir / dataset / "manifest.jsonl"


def _read_manifest(path: Path) -> list[Sample]:
    return [Sample(**json.loads(line)) for line in path.read_text().splitlines() if line.strip()]


def _write_manifest(path: Path, samples: list[Sample]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for s in samples:
            fh.write(json.dumps(asdict(s), ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# OmniDocBench
# ---------------------------------------------------------------------------
def _fetch_gt(data_dir: Path, verbose: bool = True) -> list[dict]:
    """Download (once) and cache the OmniDocBench ground-truth annotations."""
    cache = data_dir / "omnidocbench" / "OmniDocBench.json"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        if verbose:
            print(f"downloading OmniDocBench annotations (~42 MB, once) → {cache}")
        with httpx.Client(timeout=settings.http_timeout, follow_redirects=True) as c:
            with c.stream("GET", OMNIDOC_GT_URL) as r:
                r.raise_for_status()
                with cache.open("wb") as fh:
                    for chunk in r.iter_bytes(1 << 20):
                        fh.write(chunk)
    return json.loads(cache.read_text())


def _gt_to_sample(entry: dict, image_path: str) -> Sample:
    """Turn one annotated page into a `Sample`, honouring reading order."""
    info = entry.get("page_info", {})
    attr = info.get("page_attribute", {})
    dets = [d for d in entry.get("layout_dets", []) if not d.get("ignore")]
    # `order` is the annotated human reading order. It can be absent *or* explicitly
    # null, so both have to fall back to "last" rather than to None.
    dets.sort(key=lambda d: d.get("order") if isinstance(d.get("order"), int) else 1 << 30)

    blocks: list[str] = []
    tables: list[str] = []
    formulas: list[str] = []
    for d in dets:
        cat = d.get("category_type", "")
        if cat in DROP_CATEGORIES or cat.endswith("_mask"):
            continue
        if cat in TABLE_CATEGORIES:
            if html := (d.get("html") or "").strip():
                tables.append(html)
        elif cat in FORMULA_CATEGORIES:
            if latex := (d.get("latex") or "").strip():
                formulas.append(latex)
        elif cat in TEXT_CATEGORIES:
            if text := (d.get("text") or "").strip():
                blocks.append(text)

    return Sample(
        id=Path(info.get("image_path", "page")).stem,
        dataset="omnidocbench",
        image_path=image_path,
        text="\n".join(blocks),
        blocks=blocks,
        tables=tables,
        formulas=formulas,
        language=attr.get("language", "unknown"),
        doc_type=attr.get("data_source", "unknown"),
        layout=attr.get("layout", "unknown"),
    )


def _load_omnidocbench(
    limit: int,
    data_dir: Path,
    lang: str | None = None,
    subset: str = "v1.5",
    verbose: bool = True,
) -> list[Sample]:
    entries = _fetch_gt(data_dir, verbose)
    out_dir = data_dir / "omnidocbench" / "images"
    out_dir.mkdir(parents=True, exist_ok=True)

    want_lang = LANG_ALIASES.get(lang or "", lang)
    groups: dict[str, list[Sample]] = defaultdict(list)
    for e in entries:
        attr = e.get("page_info", {}).get("page_attribute", {})
        if subset not in ("all", "", None) and attr.get("subset") != subset:
            continue
        if want_lang and attr.get("language") != want_lang:
            continue
        name = e.get("page_info", {}).get("image_path", "")
        if not name:
            continue
        s = _gt_to_sample(e, str(out_dir / name))
        # A page with nothing readable annotated tells us nothing about an engine.
        if s.text or s.tables or s.formulas:
            groups[s.doc_type].append(s)

    if not groups:
        raise RuntimeError(
            f"no OmniDocBench pages match lang={lang!r} subset={subset!r}; "
            "try --subset all or a different --lang"
        )

    picked = _round_robin(groups, limit)

    # Fetch only the images for the pages we actually picked.
    with httpx.Client(timeout=settings.http_timeout, follow_redirects=True) as c:
        for i, s in enumerate(picked, 1):
            path = Path(s.image_path)
            if path.exists() and path.stat().st_size > 0:
                continue
            if verbose:
                print(f"  [{i}/{len(picked)}] {path.name}")
            r = c.get(OMNIDOC_IMG_URL + path.name)
            r.raise_for_status()
            path.write_bytes(r.content)
    return picked


# ---------------------------------------------------------------------------
# getomni-ai/ocr-benchmark
# ---------------------------------------------------------------------------
def _load_omniai(limit: int, data_dir: Path, verbose: bool = True) -> list[Sample]:
    out_dir = data_dir / "omniai" / "images"
    out_dir.mkdir(parents=True, exist_ok=True)

    with httpx.Client(timeout=settings.http_timeout, follow_redirects=True) as c:
        r = c.get(VIEWER, params={"dataset": "getomni-ai/ocr-benchmark", "config": "default", "split": "test"})
        r.raise_for_status()
        rows = r.json().get("rows", [])
        if not rows:
            raise RuntimeError("dataset-viewer returned no rows for getomni-ai/ocr-benchmark")

        samples: list[Sample] = []
        for item in rows[:limit]:
            row = item["row"]
            sid = str(row.get("id", item.get("row_idx", len(samples))))
            src = row["image"]
            src = src[0] if isinstance(src, list) else src
            url = src["src"]
            ext = ".jpg" if ".jpg" in url.split("?")[0] else ".png"
            path = out_dir / f"{sid}{ext}"
            if not path.exists() or path.stat().st_size == 0:
                if verbose:
                    print(f"  [{len(samples) + 1}/{min(limit, len(rows))}] {path.name}")
                img = c.get(url)
                img.raise_for_status()
                path.write_bytes(img.content)

            meta = _loose_json(row.get("metadata"))
            # The reference markdown is stored JSON-encoded (a quoted string) in some
            # rows and plain in others; `_loose_json` unwraps the first case.
            md = row.get("true_markdown_output") or ""
            unwrapped = _loose_json(md)
            if isinstance(unwrapped, str) and unwrapped:
                md = unwrapped

            # Run the reference through the *same* parser the predictions go through.
            # Its markdown embeds tables inline; predictions have theirs lifted out into
            # `tables` before scoring, so leaving the reference untouched would charge
            # every engine for table characters its prose was never supposed to contain.
            gt = from_markdown(md)

            samples.append(
                Sample(
                    id=sid,
                    dataset="omniai",
                    image_path=str(path),
                    text=gt.text,
                    blocks=[b for b in gt.text.split("\n\n") if b.strip()],
                    tables=gt.tables,
                    formulas=gt.formulas,
                    json_schema=row.get("json_schema") or "",
                    json_output=row.get("true_json_output") or "",
                    language="unknown",
                    doc_type=str(meta.get("format", "unknown")).lower() if isinstance(meta, dict) else "unknown",
                    layout=str(meta.get("documentQuality", "unknown")).lower() if isinstance(meta, dict) else "unknown",
                )
            )
    return samples


def _loose_json(value):
    """json.loads that returns None instead of raising — these fields are JSON-in-string."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return json.loads(value)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# public entry point
# ---------------------------------------------------------------------------
def ensure(
    dataset: str,
    limit: int,
    data_dir: Path | None = None,
    lang: str | None = None,
    subset: str = "v1.5",
    verbose: bool = True,
) -> list[Sample]:
    """Return up to `limit` cached samples for `dataset`, downloading what's missing."""
    if dataset not in DATASETS:
        raise ValueError(f"unknown dataset {dataset!r}; expected one of {', '.join(DATASETS)}")
    data_dir = Path(data_dir or settings.data_dir)
    manifest = _manifest_path(data_dir, dataset)

    # A cached manifest is reused only when it was built for the same slice — a run
    # filtered to Chinese pages must not silently return the English ones from last time.
    tag = f"{dataset}|{lang or 'all'}|{subset}"
    tag_file = manifest.with_suffix(".slice")
    if manifest.exists() and tag_file.exists() and tag_file.read_text().strip() == tag:
        cached = _read_manifest(manifest)
        if len(cached) >= limit and all(Path(s.image_path).exists() for s in cached[:limit]):
            return cached[:limit]

    if dataset == "omnidocbench":
        samples = _load_omnidocbench(limit, data_dir, lang=lang, subset=subset, verbose=verbose)
    else:
        samples = _load_omniai(limit, data_dir, verbose=verbose)

    _write_manifest(manifest, samples)
    tag_file.write_text(tag)
    return samples
