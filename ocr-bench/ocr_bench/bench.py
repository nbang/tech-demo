"""Running the benchmark: every engine over every page, scored and timed.

The shape of a run is `engines × pages`. For each pair we read the page, time it, score
the result against the annotations, and record a row. Nothing aborts a run: a page that
errors is counted as an error and the remaining pages still get read, because one 500
from an overloaded server shouldn't throw away the other nineteen pages of evidence.

Two things worth knowing about the timing:

* Each engine gets one **untimed warm-up page** first. The first call pays model download,
  weight load, and CUDA graph capture — charging that to whichever page happened to run
  first would make the numbers meaningless.
* Remote engines run `--workers` pages concurrently (they're network-bound and the server
  batches), local engines always run **one at a time** (they're CPU-bound, so overlapping
  them would just measure contention). With `--workers > 1` the reported latency includes
  server-side queueing; use `--workers 1` if you want clean per-page latency.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from . import backends, datasets, metrics
from .config import settings
from .datasets import Sample


@dataclass
class PageResult:
    """One engine's attempt at one page."""

    sample_id: str
    doc_type: str = "unknown"
    language: str = "unknown"
    seconds: float = float("nan")
    text_ned: float = float("nan")
    table_teds: float = float("nan")
    formula_sim: float = float("nan")
    order_error: float = float("nan")
    json_accuracy: float = float("nan")
    overall: float = float("nan")
    error: str = ""
    #: a failed extraction call is recorded but does NOT void the page — the
    #: transcription that already succeeded is still valid evidence.
    kie_error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


@dataclass
class EngineResult:
    engine: str
    location: str = ""
    kind: str = ""
    note: str = ""
    params: float | None = None
    precision: str = ""
    available: bool = True
    reason: str = ""
    warmup_s: float = float("nan")
    pages: list[PageResult] = field(default_factory=list)

    # --- aggregates (NaN-safe means over the pages that produced a value) ---
    def mean(self, metric: str) -> float:
        vals = [getattr(p, metric) for p in self.pages if p.ok]
        vals = [v for v in vals if v == v]  # drop NaN — the page had no table/formula/etc
        return sum(vals) / len(vals) if vals else float("nan")

    @property
    def n_ok(self) -> int:
        return sum(1 for p in self.pages if p.ok)

    @property
    def n_err(self) -> int:
        return sum(1 for p in self.pages if not p.ok)

    @property
    def error_sample(self) -> str:
        for p in self.pages:
            if p.error:
                return p.error
        return self.reason


@dataclass
class BenchResult:
    dataset: str
    limit: int
    lang: str = ""
    subset: str = ""
    workers: int = 1
    engines: list[EngineResult] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(
            {
                "dataset": self.dataset,
                "limit": self.limit,
                "lang": self.lang,
                "subset": self.subset,
                "workers": self.workers,
                "engines": [
                    {**{k: v for k, v in asdict(e).items() if k != "pages"},
                     "pages": [asdict(p) for p in e.pages]}
                    for e in self.engines
                ],
            },
            ensure_ascii=False,
            indent=2,
        )

    @classmethod
    def from_json(cls, text: str) -> "BenchResult":
        d = json.loads(text)
        engines = []
        for e in d["engines"]:
            pages = [PageResult(**p) for p in e.pop("pages", [])]
            engines.append(EngineResult(pages=pages, **e))
        return cls(
            dataset=d["dataset"],
            limit=d["limit"],
            lang=d.get("lang", ""),
            subset=d.get("subset", ""),
            workers=d.get("workers", 1),
            engines=engines,
        )


def _read_and_score(backend, sample: Sample) -> PageResult:
    """One (engine, page) cell — never raises; failures become an error row."""
    row = PageResult(sample_id=sample.id, doc_type=sample.doc_type, language=sample.language)
    try:
        t0 = time.perf_counter()
        content = backend.read(sample.image_path)
        row.seconds = round(time.perf_counter() - t0, 3)
    except Exception as e:
        row.error = f"{type(e).__name__}: {e}"[:300]
        return row

    # Structured extraction is a second, separately-prompted call. It is deliberately
    # left out of `seconds`, which measures page transcription.
    kie_reply = None
    if sample.json_schema:
        try:
            kie_reply = backend.kie(sample.image_path, sample.json_schema)
        except Exception as e:
            row.kie_error = f"{type(e).__name__}: {e}"[:300]

    s = metrics.score_page(sample, content, structured=backend.structured, kie_reply=kie_reply)
    row.text_ned = s.text_ned
    row.table_teds = s.table_teds
    row.formula_sim = s.formula_sim
    row.order_error = s.order_error
    row.json_accuracy = s.json_accuracy
    row.overall = s.overall
    return row


def _run_engine(name: str, samples: list[Sample], workers: int, verbose: bool) -> EngineResult:
    backend = backends.get(name)
    res = EngineResult(
        engine=name, location=backend.location, kind=backend.kind, note=backend.note,
        params=backend.params, precision=backend.precision,
    )

    ok, reason = backend.available()
    res.available, res.reason = ok, reason
    if not ok:
        if verbose:
            print(f"— skipping {name}: {reason}")
        return res

    try:
        # Warm up on the first page, untimed. A failure here is usually terminal (wrong
        # endpoint, missing weights) but we let the real pages report it properly.
        if verbose:
            print(f"  warming up {name} (untimed)...")
        t0 = time.perf_counter()
        try:
            backend.warmup(samples[0].image_path)
            res.warmup_s = round(time.perf_counter() - t0, 3)
        except Exception as e:
            if verbose:
                print(f"    ! warmup failed: {type(e).__name__}: {e}")

        # Local engines are CPU-bound: running them concurrently measures contention,
        # not the engine. Remote engines are network-bound and benefit from overlap.
        n_workers = workers if backend.location == "remote" else 1
        if n_workers > 1:
            with ThreadPoolExecutor(max_workers=n_workers) as pool:
                res.pages = list(pool.map(lambda s: _read_and_score(backend, s), samples))
        else:
            res.pages = [_read_and_score(backend, s) for s in samples]
    finally:
        backend.close()

    if verbose:
        overall = res.mean("overall")
        shown = f"{overall:.1f}" if overall == overall else "n/a"
        print(
            f"  {name}: overall={shown}  text_ned={_fmt(res.mean('text_ned'))}  "
            f"TEDS={_fmt(res.mean('table_teds'))}  {res.mean('seconds'):.2f}s/page  ({res.n_err} err)"
        )
    return res


def _fmt(x: float) -> str:
    return "n/a" if x != x else f"{x:.3f}"


def run(
    engines: list[str],
    dataset: str = "omnidocbench",
    limit: int = 20,
    lang: str | None = None,
    subset: str = "v1.5",
    workers: int | None = None,
    verbose: bool = True,
) -> BenchResult:
    workers = settings.workers if workers is None else workers
    samples = datasets.ensure(dataset, limit, lang=lang, subset=subset, verbose=verbose)
    if not samples:
        raise RuntimeError(f"no samples for dataset={dataset!r}")

    if verbose:
        print(f"\n{len(samples)} pages from {dataset}; {len(engines)} engine(s)\n")

    result = BenchResult(
        dataset=dataset, limit=len(samples), lang=lang or "", subset=subset, workers=workers
    )
    for name in engines:
        if verbose:
            print(f"> {name}")
        result.engines.append(_run_engine(name, samples, workers, verbose))
    return result
