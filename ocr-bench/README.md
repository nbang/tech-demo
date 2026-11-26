# ocr-bench

**Which open-source OCR engine should read your documents?** This scores thirteen of them
on the same pages, against real human annotations, and reports where each one wins and
loses. Reading a document is not one skill — transcribing prose, rebuilding a table,
recognizing a formula and following a page's reading order are four different problems,
and the engine that wins one routinely loses another. So they're measured separately.

```
                   OmniDocBench page          human annotations for that page
                   (real book / newspaper /   ┌──────────────────────────────┐
                    exam / slide / notes)     │ text blocks + reading order  │
                            │                 │ tables as HTML               │
                            │                 │ formulas as LaTeX            │
                            ▼                 └──────────────────────────────┘
      ┌─────────────────────────────────────┐                │
      │  engine.read(page)                  │                │
      │                                     │                │
      │  remote: DeepSeek · GLM · Paddle…   │                │
      │      one image → one /v1 call       │                │
      │  local:  PP-Structure · RapidOCR…   │                │
      │      no GPU, no server              │                │
      └─────────────────────────────────────┘                │
                            │                                │
                            ▼                                ▼
              prose · tables · formulas   ────▶   normalize both sides, then
                                                  ┌────────────────────────────┐
                                                  │ text   → edit distance  ↓  │
                                                  │ tables → TEDS           ↑  │
                                                  │ formula→ LaTeX distance ↑  │
                                                  │ order  → Kendall tau    ↓  │
                                                  └────────────────────────────┘
                                                              │
                                            leaderboard + breakdown by document
                                            type and language + per-page CSV
```

Everything is one interface — `read(image) → prose, tables, formulas` — so a 0.9B model
on a GPU box and a 1985 C++ binary on your laptop are scored by exactly the same code.

## The engines

| key | where | kind | what it is |
|---|---|---|---|
| `deepseek-ocr` | remote | 3B VLM | DeepSeek-OCR-2 — grounded markdown, returns `<\|ref\|>`/`<\|det\|>` boxes |
| `unlimited-ocr` | remote | 3B VLM | Baidu **Unlimited-OCR-2** (MIT) — DeepSeek-OCR lineage with sparse sliding-window attention; needs Baidu's patched SGLang |
| `glm-ocr` | remote | 0.9B VLM | Zhipu **GLM-OCR** (MIT) — topped OmniDocBench v1.5 at 1/260th the size of the big VLMs |
| `paddleocr-vl` | remote | 0.9B VLM | Baidu **PaddleOCR-VL 1.6** — the VLM at the heart of PP-StructureV3 |
| `mineru` | remote | 1.2B VLM | **MinerU2.5** — two passes: layout on a downsampled page, then native-res recognition |
| `dots-ocr` | remote | 1.7B VLM | RedNote **dots.ocr** — answers with layout JSON (bbox + category + text) |
| `olmocr` | remote | 7B VLM | AllenAI **olmOCR-2** — markdown with YAML front matter |
| `hunyuan-ocr` | remote | 1B VLM | Tencent **HunyuanOCR** — strong on photographed, in-the-wild documents |
| `qwen3-vl` | remote | 8B VLM | **The control.** A strong generalist VLM with no OCR training — the gap is the point |
| `*-mlx` (7 engines) | local | 8-bit VLMs | Seven of the VLMs above, in-process on Apple Silicon through mlx-vlm — no GPU box. See [Running the VLMs on a Mac](#running-the-vlms-on-a-mac-mlx) |
| `pp-structure` | local | pipeline | PaddleOCR **PP-StructureV3** — layout + table + reading order, on a CPU |
| `rapidocr` | local | ONNX | PP-OCR detection + recognition via ONNX Runtime — text lines only; fine for one line or a cropped region, not full pages |
| `tesseract` | local | classic | The floor. Still the default in a lot of production pipelines |

The three local engines exist so the benchmark says something useful **before you have a
GPU box**, and so the VLMs have a floor to be measured against. `qwen3-vl` is there to
answer a question people actually have: how much does OCR-specific training buy over a
good general VLM?

## Setup

```bash
cd ocr-bench
python -m venv .venv && source .venv/bin/activate

pip install -e .                  # the benchmark + all remote engines
pip install -e '.[local]'         # + RapidOCR      (~50MB, runs anywhere)
pip install -e '.[tesseract]'     # + Tesseract     (also: brew install tesseract tesseract-lang)
pip install -e '.[paddle]'        # + PP-StructureV3 (~1GB, pulls in paddlepaddle)
pip install -e '.[mineru]'        # + MinerU's two-pass client
pip install -e '.[mlx]'           # + the *-mlx engines on Apple Silicon (mlx-vlm + mineru-vl-utils)
pip install -e '.[pdf,ui]'        # + the PDF pipeline and the web UI

cp .env.example .env              # then set a base URL for each model you serve
ocr-bench engines                 # what can run right now, and why the rest can't
```

Nothing is required to get started: with no `.env` at all, the local engines still run.

### Serving the remote engines

Each model is its own `vllm serve` on its own port; set the matching `OCRB_*_BASE_URL`.

```bash
vllm serve zai-org/GLM-OCR --allowed-local-media-path / --port 8001          # OCRB_GLM_BASE_URL
vllm serve PaddlePaddle/PaddleOCR-VL-1.6 --max-model-len 8192 \
           --limit-mm-per-prompt image=1 --port 8002                        # OCRB_PADDLEVL_BASE_URL
vllm serve deepseek-ai/DeepSeek-OCR-2 --trust-remote-code --port 8000       # OCRB_DEEPSEEK_BASE_URL
vllm serve opendatalab/MinerU2.5-2509-1.2B --port 8003                      # OCRB_MINERU_BASE_URL
vllm serve allenai/olmOCR-2-7B-1025 --port 8005                             # OCRB_OLMOCR_BASE_URL
```

**Unlimited-OCR-2** (`OCRB_UNLIMITED_BASE_URL`) doesn't run on stock vLLM. Baidu ships a
patched SGLang wheel inside the model repo, and it needs a CUDA GPU (the card tested on an
A800-80GB). On the GPU box:

```bash
hf download baidu/Unlimited-OCR-2 --local-dir Unlimited-OCR-2 && cd Unlimited-OCR-2
uv venv --python 3.10 && source .venv/bin/activate
uv pip install wheel/sglang-0.5.20.dev13+g75b9b06b02-py3-none-any.whl pymupdf==1.27.2.2 fastokens==0.3.2
# then the card's `python -m sglang.launch_server … --served-model-name Unlimited-OCR-2
#   --chat-template unlimited-ocr --enable-custom-logit-processor … --port 10000`
# with its SGLANG_UOCR_* env vars, copied from the model card as-is.

# Print the anti-loop n-gram processor and paste it into OCRB_UNLIMITED_NGRAM_PROCESSOR:
python -c "from sglang.srt.sampling.custom_logit_processor import DeepseekOCRNoRepeatNGramLogitProcessor as P; print(P.to_str())"
```

The engine sends exactly the card's single-page request: image first, then
`<PAGE><image>Multi page parsing.`, gundam tiling, and the card's `custom_params`. Without
the n-gram processor it still runs, but its note warns you, because repetition loops on
dense pages would show up as lower scores.

On a Mac, `unlimited-ocr-mlx` runs the community 8-bit build instead; see the next section.

Both engines parse the model's native output, one `<BLOCK>label[x0, y0, x1, y1]<FORK>text`
line per layout element: `table` blocks are HTML, `equation` blocks are `$$…$$`, and
`header`/`footer`/`page_number`/`image` blocks are dropped, as for dots.ocr.

`.env.example` lists all nine with their launch flags. Engines without a URL are listed
as "no endpoint" and skipped with that reason printed — a run never fails because you
haven't served everything.

### Running the VLMs on a Mac (MLX)

The `*-mlx` engines run the same models with the same prompts and parsers as the remote
engines, but in-process through [mlx-vlm](https://github.com/Blaizzy/mlx-vlm) ≥ 0.8.0
on 8-bit weights. They're local engines, so they run one page at a time.

| engine | model (latest version) | params | size | 8-bit build |
|---|---|---|---|---|
| `hunyuan-ocr-mlx` | HunyuanOCR-1.5 | 1.00B | XS | convert locally (script) |
| `paddleocr-vl-mlx` | PaddleOCR-VL-1.6 | 0.96B | XS | convert locally |
| `glm-ocr-mlx` | GLM-OCR | 1.11B | S | `mlx-community/GLM-OCR-8bit` |
| `mineru-mlx` | MinerU2.5-Pro-2605 | 1.16B | S | convert locally |
| `dots-ocr-mlx` | dots.ocr | 3.04B | M | `mlx-community/dots.ocr-8bit` |
| `unlimited-ocr-mlx` | Unlimited-OCR-2 | 3.34B | M | `mlx-community/Unlimited-OCR-2-8bit` |
| `deepseek-ocr-mlx` | DeepSeek-OCR-2 | 3.39B | M | `mlx-community/DeepSeek-OCR-2-8bit` |

Three models have no mlx-community 8-bit upload, so you convert them once into `models/`
(git-ignored), the path the engines look for:

```bash
.venv/bin/python -m mlx_vlm.convert --hf-path PaddlePaddle/PaddleOCR-VL-1.6 -q --q-bits 8 --mlx-path models/PaddleOCR-VL-1.6-8bit
.venv/bin/python -m mlx_vlm.convert --hf-path opendatalab/MinerU2.5-Pro-2605-1.2B -q --q-bits 8 --mlx-path models/MinerU2.5-Pro-2605-8bit
.venv/bin/python scripts/convert_hunyuan15.py          # → models/HunyuanOCR-1.5-8bit
```

HunyuanOCR needs the script: the repo root is now HunyuanOCR-1.5 (1.0 moved to `v1.0/`),
and a plain `mlx_vlm.convert` of it fails on mlx-vlm 0.8.0. The script renames the vision
`model_type`, drops a duplicate `lm_head` that is byte-identical to the tied embeddings,
and restores the quantization block and the chat template the converter loses. Without
the chat template the model loads but writes garbage.

These three builds keep some layers in bf16, so they average more than 8 bits per weight:
PaddleOCR-VL 9.6, HunyuanOCR-1.5 11.9 and MinerU 12.8. The report's precision column
says so.

`OCRB_<KEY>_MLX_MODEL` points an engine at any other build, such as a bf16 one for a
quantization check. The keys are `UNLIMITED`, `DEEPSEEK`, `GLM`, `DOTS`, `PADDLEVL`,
`HUNYUAN` and `MINERU`.

Caveats:
- These are community ports, not the vendors' runtimes. For example, `unlimited-ocr-mlx`
  has no Baidu anti-loop processor, and `mineru-mlx` runs opendatalab's own two-pass client
  on its MLX backend.
- They run in-process because `mlx_vlm.server` 0.8.0 fails image requests for some of
  these models ("There is no Stream(gpu, …) in current thread").
- mineru-vl-utils' own `[mlx]` extra pins `mlx-vlm<0.8.0`, so the `[mlx]` extra here
  installs the base package and uses mlx-vlm 0.8.0.

The report opens with a **Summary**: each engine's size class (XXS < 0.1B, XS < 1B,
S 1–3B, M 3–10B), parameter count, precision, seconds per page, text accuracy per language
(100 × (1 − edit distance) over prose), the overall score, and the gap to `tesseract`,
the baseline. Engine-level downloads are large, so on a slow link set
`HF_HUB_DISABLE_XET=1`: Hugging Face's Xet transfer stalled completely on one network
where plain HTTP ran at ~0.7 MB/s.

## Usage

```bash
ocr-bench engines                                   # inventory + readiness
ocr-bench download -n 20                            # cache 20 pages + annotations

ocr-bench run --engines ready -n 20                 # everything that can run
ocr-bench run --engines glm-ocr,paddleocr-vl,rapidocr -n 50 -o results/run.json --csv results/run.csv
ocr-bench run --lang zh -n 30                       # Chinese pages only
ocr-bench run --subset table_hard -n 30             # the hard-table slice
ocr-bench run --dataset omniai -n 20                # adds structured extraction (JSON/KIE)
ocr-bench run --workers 1                           # clean per-page latency, no queueing

ocr-bench report results/run.json --csv out.csv     # re-render tables later
ocr-bench read page.png --engine glm-ocr            # one page, one engine — see the output
ocr-bench read page.png --engine dots-ocr --raw     # the untouched reply, before parsing
```

A real run, two local engines on eight pages — note that the averages hide the
interesting part, which is in the breakdown:

```
| engine      | where | overall ↑ | text NED ↓ | order err ↓ | s/page |
|-------------|-------|-----------|------------|-------------|--------|
| `tesseract` | local | 47.9      | 0.521      | 0.000       | 7.85   |
| `rapidocr`  | local | 44.8      | 0.552      | 0.000       | 3.28   |

By language (overall)
| engine      | english | simplified_chinese |
| `tesseract` | 75.3    | 31.4               |
| `rapidocr`  | 56.0    | 38.1               |
```

Tesseract is comfortably ahead on English and clearly behind on Chinese, while RapidOCR
is 2.4× faster. Both collapse on newspapers (7/100) — multi-column layout is exactly what
line-level OCR cannot do, and exactly what the document VLMs were built for.

**Use RapidOCR for single-line or cropped-region recognition only, not full pages.** It
reads each line well. On a full page it has no reading order, so columns are interleaved,
and the default `ch` recognizer often drops the spaces between English words. RapidAI's
docs publish no page-level accuracy. Any good numbers you see for PP-OCR are per-line
recognition scores, which this benchmark doesn't measure. On the M4 9-engine run it is the
only engine below Tesseract (49.2 vs 54.0 overall) despite being the fastest (1.2 s/page).

## The data

| `--dataset` | pages | what it adds |
|---|---|---|
| `omnidocbench` (default) | 981 + hard subsets | The set published numbers are quoted against. Real books, newspapers, exam papers, slides, handwritten notes — annotated per block with text, table HTML, formula LaTeX and reading order. |
| `omniai` | 23 | Small and quick, and ships a **JSON schema + expected JSON** per page, so it scores structured extraction as well as transcription. |

Only the pages you sample are downloaded. OmniDocBench's annotation file (~42 MB) is
fetched once and cached; a `-n 20` run then pulls twenty images, not a corpus. Sampling
is deterministic and **stratified by document type**, so `-n 20` spans books, slides,
newspapers and notes instead of returning twenty pages of the same book — and gives you
the same twenty pages on every machine.

`--lang en|zh|zh-tw|mixed` and `--subset v1.5|equation_hard|layout_hard|table_hard|all`
slice it further.

## The metrics

| metric | measures | good |
|---|---|---|
| **text NED** | normalized edit distance over the page's prose | 0.0 |
| **table TEDS** | tree-edit similarity — cell text *and* row/column structure | 1.0 |
| **formula** | edit distance over normalized display LaTeX | 1.0 |
| **order error** | Kendall-tau distance between annotated and produced reading order | 0.0 |
| **JSON accuracy** | leaf-level agreement on schema-driven extraction (`omniai`) | 1.0 |
| **overall** | mean of (1 − text NED), TEDS and formula, ×100 | 100 |

Fair comparison is mostly a normalization problem, and the normalizer is where most of
the care went. Reference and hypothesis are folded the same way — markdown decoration
stripped, Unicode NFKC-folded, smart quotes unified, case folded, and **spaces between
CJK characters deleted**, because Chinese isn't space-delimited and whether a model
inserts them is not a reading error. See [ocr_bench/metrics.py](ocr_bench/metrics.py).

Two details that would silently skew results if they were left alone:

- **Tables and formulas are lifted out of the prose before the text metric runs**, on
  both sides. The annotations keep them as separate categories, so leaving a model's
  table HTML inside its prose would charge it for characters the reference never had —
  penalizing exactly the models that produced well-formed tables.
- **Engines are only scored on what they claim.** RapidOCR and Tesseract have no concept
  of a table, so tables read `—`, not `0.0`. Scoring them zero would say they tried and
  failed. Same for structured extraction: an engine with no schema mode isn't asked, and
  isn't scored.

### Where these numbers differ from published ones

They are comparable **between the engines run here**, and are *not* reproductions of
leaderboard scores. Three deliberate differences, all forced by the fact that a plain
`/v1/chat/completions` reply carries no bounding boxes:

1. **Formulas** are scored by LaTeX edit distance, not CDM (which renders both formulas
   and compares them visually). Formatting-only differences are normalized away, but
   this is still harsher than CDM.
2. **Tables and formulas** are matched to ground truth by best similarity rather than by
   box overlap, and **reading order** is a Kendall-tau proxy over where each annotated
   block turns up in the output.
3. **Every model gets one whole page in one call.** This is the honest catch: several of
   these models are, in their raw form, *element-level* recognizers, and their published
   scores come from an SDK that runs layout detection first and then calls the model once
   per region. **PaddleOCR-VL and GLM-OCR will score below their published numbers here.**
   Single-call whole-page parsing is a harder task than the one the leaderboard measures —
   it's also the task most people actually put these models to. Each affected engine says
   so in its `note`, and the note is printed with the results.

Each engine is prompted with **its own documented prompt** — `OCR:` for PaddleOCR-VL,
`Text Recognition:` for GLM-OCR, the layout-JSON prompt for dots.ocr, and so on, quoted
from the model cards in [backends/remote.py](ocr_bench/backends/remote.py). Handing a
generic "convert this to markdown" to a model trained to answer `OCR:` would measure
prompt mismatch, not OCR quality. Decoding parameters are shared by every engine so the
comparison isn't accidentally measuring two different temperatures.

## Also here: `pdf2md`

The PDF pipeline this project grew out of, unchanged. It reads a PDF's **embedded text
layer** locally with [pdf-inspector](https://github.com/firecrawl/pdf-inspector) — exact
characters, milliseconds, no GPU — and spends the model only on pages that don't have
one. A born-digital report converts in ~15 ms without touching a GPU; a scan of the same
document goes through DeepSeek-OCR; a mixed PDF gets each page handled the right way in
one pass.

```bash
pip install -e '.[pdf]'
ocr-bench inspect examples/invoice-mixed.pdf     # which pages would need OCR — free
ocr-bench pdf2md  examples/invoice-mixed.pdf -o out.md
ocr-bench pdf2md  report.pdf --strategy native   # never touch the GPU
ocr-bench markdown page.png                      # single image, DeepSeek's grounded mode
ocr-bench ui                                     # Gradio: PDF tab + image tab
```

`--strategy auto` (default) routes per page; `native` never calls the model; `ocr` forces
every page through it. `pdf2md` exits **1** if any page went unread, while still writing
the pages that converted — one bad page in a 200-page scan shouldn't discard the other
199, but a script shouldn't ship a Markdown file with silent holes either.

## Layout

- [ocr_bench/datasets.py](ocr_bench/datasets.py) — the two page sets, stratified sampling, caching
- [ocr_bench/metrics.py](ocr_bench/metrics.py) — normalization + the five metrics
- [ocr_bench/tables.py](ocr_bench/tables.py) — HTML/Markdown table parsing + TEDS
- [ocr_bench/parse.py](ocr_bench/parse.py) — each engine's output dialect → one shape
- [ocr_bench/backends/](ocr_bench/backends/) — `base.py` (the contract), `remote.py` (the nine VLMs + their prompts), `local.py` (CPU engines)
- [ocr_bench/bench.py](ocr_bench/bench.py) — orchestration, warm-up, timing
- [ocr_bench/report.py](ocr_bench/report.py) — leaderboard, breakdowns, CSV
- [ocr_bench/client.py](ocr_bench/client.py) — the one OpenAI-compatible chat client
- [ocr_bench/pdf.py](ocr_bench/pdf.py) · [pdf2md.py](ocr_bench/pdf2md.py) — the PDF pipeline
- [ocr_bench/cli.py](ocr_bench/cli.py) · [ui.py](ocr_bench/ui.py) — CLI and Gradio UI
- [docs/huong-dan-ocr-bench.md](docs/huong-dan-ocr-bench.md) — hướng dẫn tiếng Việt

## Notes / assumptions

- **A small `-n` is a smoke test, not a verdict.** Twenty pages across ten document types
  is three pages of newspaper. Use `-n 100+` before believing a gap of a few points, and
  read the per-document-type breakdown rather than the average.
- One page erroring doesn't abort anything — errors are counted per engine and the
  reason is printed. A failed extraction call doesn't void a page whose transcription
  succeeded.
- Each engine gets one **untimed warm-up page** before timing starts, so model load and
  CUDA graph capture aren't charged to whichever page happened to run first.
- Remote engines run `--workers` pages concurrently; local engines always run one at a
  time, since overlapping CPU-bound work would measure contention rather than the engine.
  With `--workers > 1`, `s/page` includes server-side queueing.
- Latency is **your** latency: local timings are your CPU, remote timings include the
  network and however you launched vLLM. They are not model-intrinsic numbers.
- Adding an engine is a subclass with a name, a prompt and an endpoint key — see the
  bottom of [backends/remote.py](ocr_bench/backends/remote.py).
