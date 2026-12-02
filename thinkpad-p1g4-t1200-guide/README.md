# Lenovo ThinkPad P1 Gen 4i (NVIDIA T1200 4 GB) — Local AI Inference Guide

Hardware-tuned guide for running fast, private local AI models (≤ 4 GB VRAM) on the **Lenovo ThinkPad P1 Gen 4i (`20Y3CTO1WW`)** **without Ollama**, focusing on 2026 sub-4B models and runtimes that work well on Turing **TU117** silicon.

---

## 1. Detected Notebook & Hardware Specs

Captured via `nvidia-smi` and WMI (`2026-12-02`):

| Component | Spec | Inference Implication |
| :--- | :--- | :--- |
| **Notebook** | **Lenovo ThinkPad P1 Gen 4i** (`20Y3CTO1WW`, hostname `LAPTOP-BANG`) | Thin workstation chassis — monitor thermals on sustained 60W dGPU loads; plug in on Balanced/Performance power mode. |
| **OS** | Microsoft Windows 11 Pro (`10.0.26300`) | Native Windows CUDA binaries (`llama-server`, ONNX Runtime) work out of the box without WSL2 overhead. |
| **CPU** | Intel Core i7-11800H (8C / 16T, 2.30 GHz base, Tiger Lake-H) | Strong host CPU (with AVX-512) for hybrid MoE offloading or background preprocessing. |
| **System RAM** | **32 GB DDR4-2667** dual-channel (2 × 16 GB: Samsung + SK Hynix, `31.73 GB` usable) | ~42.7 GB/s theoretical (~30–35 GB/s real) memory bandwidth; enables hybrid CPU+GPU **Mixture-of-Experts (MoE)** offloading at ~10–20 tok/s. |
| **Integrated GPU** | Intel UHD Graphics (Driver `32.0.101.7085`) | Drives the Windows display (`Disp.A: Off` on the T1200), keeping almost all 4 GB of dGPU VRAM free for inference. |
| **Discrete GPU** | **NVIDIA T1200 Laptop GPU** (Turing `TU117`, `sm_75`, 1,024 CUDA cores, 60W TGP) | **No Tensor Cores, no BF16, no FP8.** Standard CUDA + `dp4a` (`INT8`) math paths only. |
| **VRAM** | 4,096 MiB GDDR6 (**3,935 MiB free**, 128-bit, 5001 MHz mem clock, ~160 GB/s) | Fits 2B–4B `Q4_K_M` models + 8K–16K quantized KV cache 100% in VRAM at **~40–70+ tok/s** decode. |
| **GPU Driver / CUDA** | Driver `621.47` (`32.0.16.2147`) / CUDA UMD `13.5` | Supports latest `llama.cpp` CUDA 12/13 prebuilt Windows binaries. |
| **Storage** | 1 TB NVMe SSD (`SAMSUNG MZVL21T0HCLR-00BL7` / PM9A1 PCIe 4.0, ~954 GB usable) | Very fast cold-loading of 1–3 GB GGUF models (<1–2 s), making on-demand model swapping painless. |

---

## 2. Runtime Choice (Why Not Ollama, vLLM, or ExLlamaV3?)

Because `TU117` (same silicon family as GTX 1650/1650 Ti) has **no physical Tensor Cores**:

| Runtime | Verdict for T1200 | Reason |
| :--- | :--- | :--- |
| **`llama-server` (`llama.cpp` CUDA)** | **Primary (Recommended)** | Single native binary, zero Ollama wrapper overhead, day-0 support for hybrid architectures (Qwen3.5, Gemma 4), quantized `MMQ`/`dp4a` CUDA kernels that don't require Tensor Cores, Flash Attention, KV-cache quantization, and prompt caching. |
| **ONNX Runtime (`CUDA` EP)** | **Recommended (Non-LLM)** | Best runtime for embeddings, rerankers, OCR, TTS (`Kokoro`), and image/audio models on Windows. |
| **CTranslate2 (`int8` / `fp16`)** | **Recommended (Audio)** | Fast quantized inference for `faster-whisper` / audio models without BF16. |
| **ExLlamaV3 / TabbyAPI** | **Skip** | Optimized for Tensor Core `mma.sync` kernels (`RTX` cards); no benefit and higher risk of slow fallbacks/errors on `TU117`. |
| **vLLM / SGLang / TensorRT-LLM** | **Skip** | High VRAM overhead, Linux/WSL2 friction, and heavy dependence on Tensor Cores / FP8 / FlashAttention-2+. |
| **Ollama** | **Skip** | Extra daemon/wrapper overhead and conservative defaults compared to calling `llama-server` directly. |

> **Key Performance Bottleneck on TU117:** Token generation (decode) is memory-bandwidth bound and feels fast. Prompt processing (prefill) is compute-bound without Tensor Cores, so **prompt caching (`--cache-reuse`)** and **hybrid linear-attention models** (like `Qwen3.5`) give the biggest real-world speedup.

---

## 3. Suggested Use Cases & 2026 Models (≤ 4 GB VRAM)

### A. General Assistant, Reasoning & Native Multimodal (100% VRAM)
| Model | Quant | Est. VRAM | Strengths & Use Cases |
| :--- | :--- | :--- | :--- |
| **Qwen3.5-4B** *(Apache 2.0)* | `Q4_K_M` / `IQ4_XS` | ~2.5–3.0 GB | Native text + vision, strong reasoning/coding, **hybrid linear-attention** drastically cuts KV-cache size for long context. |
| **Gemma 4 E4B** *(Apache 2.0)* | `Q4_K_M` | ~2.6–3.1 GB | On-device multimodal (text/image/audio), strong agentic tool-calling and reasoning. |
| **SmolLM3-3.1B** *(Apache 2.0)* | `Q4_K_M` | ~2.0–2.3 GB | Toggleable `/think` & `/no_think` reasoning modes, native tool-calling, generous KV headroom. |
| **Qwen3.5-2B** / **Gemma 4 E2B** | `Q4_K_M` / `Q8_0` | ~1.4–2.4 GB | Ultra-fast local router, PII redaction before cloud calls, instant summarization, high context budget. |
| **Ministral 3 (~3B)** | `Q4_K_M` | ~2.0–2.3 GB | Low-latency edge model tuned for structured JSON and function calling. |
| **Liquid AI `LFM3-1.7B` / `LFM3-VL-2B`** | `Q4_K_M` / `Q8_0` | ~1.2–2.0 GB | Non-transformer hybrid architecture built for maximum speed and minimal memory footprint. |

### B. Local Document OCR & Screenshot Parsing
| Model | Est. VRAM | Use Cases |
| :--- | :--- | :--- |
| **GLM-OCR (~0.9B)** | ~1.0–1.5 GB | Dense PDFs, tables, math formulas, code-block extraction to Markdown/JSON. |
| **LightOnOCR-2/3 (~1.2B)** | ~1.2–1.8 GB | Fast document parsing; small enough to run alongside a 1.5B–2B text model. |
| **Qwen3.5-4B** / **MiniCPM-V 4.6 (Q4)** | ~2.5–3.2 GB | Screenshot-to-code, UI layout parsing, auto-tagging/renaming screenshots. |

### C. Zero-Latency Local Code Autocomplete (IDE FIM)
| Model | Quant | Est. VRAM | Use Cases |
| :--- | :--- | :--- | :--- |
| **Qwen2.5-Coder-3B** | `Q4_K_M` | ~2.1 GB | Dedicated native Fill-in-the-Middle (FIM) inline autocomplete across 40+ languages. |
| **Qwen2.5-Coder-1.5B** | `Q4_K_M` / `Q8_0` | ~1.1–1.7 GB | Sub-second tab completion when you want spare VRAM for another local tool. |

### D. Private Local Voice (STT & TTS)
| Role | Model | Est. VRAM | Use Cases |
| :--- | :--- | :--- | :--- |
| **Streaming STT** | **NVIDIA Nemotron 3.5 ASR Streaming (0.6B)** | ~2.0–2.5 GB | Live dictation or local voice assistant (~220 ms end-of-speech latency). |
| **Batch STT** | **NVIDIA Parakeet TDT (0.6B)** | ~2.0–2.5 GB | Ultra-fast meeting/lecture transcription with timestamps (much faster than Whisper). |
| **Multilingual STT** | **`faster-whisper` (`large-v3-turbo`, `int8`)** | ~2.0–3.0 GB | Best fallback when you need 99+ language coverage (e.g., Vietnamese + English mix). |
| **Ultra-Fast TTS** | **Kokoro-82M** | <0.5 GB | Near-instant natural English TTS (Apache 2.0); runs comfortably alongside STT. |
| **Multilingual TTS** | **Qwen3-TTS (0.6B)** | ~2.5–3.0 GB | Multilingual synthesis with text-controlled tone/style. |
| **Voice Cloning** | **Chatterbox (0.5B–1B)** | ~3.0–3.5 GB | Fast local conversational voice cloning (MIT license). |

### E. Embeddings, Reranking & Media Utilities
* **Local RAG / Semantic Search (<1 GB):** `nomic-embed-text`, `bge-m3`, `bge-reranker-v2-m3` — index thousands of Markdown notes, PDFs, or codebases in seconds via `llama-server --embedding` or ONNX Runtime.
* **Audio / Image Cleanup (<2 GB):** `DeepFilterNet` (mic noise cancellation), `Demucs` (vocal/stem separation), `RMBG-2.0` / `SAM 2 Tiny` (batch background removal), `Real-ESRGAN` (image upscaling).

### F. Bonus: Hybrid MoE Offloading (Leveraging Your 32 GB RAM)
Because you have **31.7 GB system RAM** + an 8-core CPU + **3.93 GB free VRAM**, you are not strictly limited to dense 4B models when you need higher intelligence and can accept **~10–20 tok/s**:
* Keep attention layers, shared layers, and the KV cache on the T1200 while placing sparse MoE expert tensors in system RAM using `llama-server`'s `-ot` (override tensor) flag.

---

## 4. Setup Quickstart (Windows + PowerShell)

### Step 1: Install `llama.cpp` (CUDA Build)
Option A — via `winget`:
```powershell
winget install ggml.llamacpp
```

Option B — portable zip (recommended to ensure the exact CUDA build):
1. Download the latest `llama-bXXXX-bin-win-cuda-12.x-x64.zip` (and `cudart-llama-bin-win-cuda-12.x-x64.zip` if needed) from the official [ggml-org/llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases).
2. Extract to a folder such as `C:\tools\llama.cpp\` and add it to your `PATH`.
3. Verify CUDA sees the T1200:
   ```powershell
   llama-server --list-devices
   ```

### Step 2: Launch Profiles Tuned for T1200

All profiles expose an OpenAI-compatible API at `http://127.0.0.1:8080/v1` and a built-in Web UI at `http://127.0.0.1:8080`.

#### Profile 1 — General / Multimodal Daily Driver (`Qwen3.5-4B` or `Gemma 4 E4B`)
```powershell
llama-server `
  -m .\models\Qwen3.5-4B-Q4_K_M.gguf `
  -ngl 99 `
  -c 8192 `
  -fa on `
  -ctk q8_0 -ctv q8_0 `
  --cache-reuse 256 `
  --host 127.0.0.1 --port 8080
```
*(Add `--mmproj .\models\mmproj-Qwen3.5-4B-f16.gguf` when using vision inputs; watch `nvidia-smi` to confirm total VRAM stays under `3900 MiB`.)*

#### Profile 2 — Fast IDE Tab-Autocomplete (FIM with `Qwen2.5-Coder-3B`)
```powershell
llama-server `
  -m .\models\Qwen2.5-Coder-3B-Q4_K_M.gguf `
  -ngl 99 `
  -c 4096 `
  -fa on `
  -ctk q8_0 -ctv q8_0 `
  --cache-reuse 256 `
  --host 127.0.0.1 --port 8012
```
Connect VS Code / Neovim using **Continue.dev** (OpenAI/llama.cpp FIM provider) or **llama.vim** pointing at `http://127.0.0.1:8012`.

#### Profile 3 — Local Embeddings Server (for RAG / Obsidian / Code Search)
```powershell
llama-server `
  -m .\models\bge-m3-Q8_0.gguf `
  -ngl 99 `
  --embeddings `
  --pooling cls `
  --host 127.0.0.1 --port 8081
```

#### Profile 4 — Hybrid MoE Offload (GPU Attention + CPU RAM Experts)
```powershell
llama-server `
  -m .\models\<moe-model>-Q4_K_M.gguf `
  -ngl 99 `
  -ot ".ffn_.*_exps.=CPU" `
  -t 8 `
  -c 8192 `
  -fa on `
  -ctk q8_0 -ctv q8_0 `
  --host 127.0.0.1 --port 8080
```

### Step 3: Benchmark Your Exact Speeds
Before tuning flags further, measure prompt processing (`pp512`) and token generation (`tg128`) directly on the T1200:
```powershell
llama-bench -m .\models\Qwen3.5-4B-Q4_K_M.gguf -ngl 99 -fa 1 -p 512 -n 128
```

---

## 5. T1200 Tuning Checklist

- [ ] **Verify 0% layer spill:** Run `nvidia-smi` while loaded. Ensure `llama-server.exe` uses **≤ 3,850 MiB** and check server logs for `offloaded X/X layers to GPU`. Even 1–2 layers spilling to system RAM cuts dense decode speed drastically.
- [ ] **Always quantize KV cache:** Use `-fa on -ctk q8_0 -ctv q8_0` (halves KV memory with minimal quality impact). Drop to `q4_0` only if pushing 16K–32K context.
- [ ] **Keep `--cache-reuse 256` enabled:** Compensates for TU117's slower non-Tensor-Core prefill when reusing system prompts, tools, or documents across turns.
- [ ] **Avoid BF16 / FP8 builds:** Stick to `Q4_K_M`, `IQ4_XS`, `Q5_K_M`, or `Q8_0` GGUFs (and `int8`/`fp16` in ONNX/CTranslate2).
- [ ] **Watch laptop thermals:** The T1200 is rated up to **60W** here; sustained inference will heat up the chassis—keep laptop power mode on Balanced/Performance when plugged in for full boost clocks.

---

## 6. Running Clamshell / Headless (Lid Closed)

Yes, Windows 11 supports lid-closed operation natively (even **without** an external monitor attached, unlike macOS clamshell mode), **with one hardware caveat specific to the ThinkPad P1 Gen 4i**:

* **Thermal caveat (important):** The P1 Gen 4i pulls cooling air **through the keyboard deck** as well as the bottom vents. Under light/intermittent inference (chat, IDE autocomplete, occasional OCR), lid-closed is fine. Under **sustained heavy GPU/CPU loads**, closing the lid fully restricts keyboard intake, raises deck heat against the display panel, and triggers thermal throttling sooner.
  * **Best practice for heavy sustained jobs:** Prop the lid slightly ajar (~1–2 cm) or elevate the back of the chassis on a riser/stand, and never use a silicone keyboard cover.
* **Windows setting (Plugged in → Do nothing on lid close):**
  ```powershell
  # Set lid close action on AC power to "Do nothing" (0 = Do nothing, 1 = Sleep)
  powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
  powercfg /setactive SCHEME_CURRENT
  ```
  *(Or GUI: Control Panel → Power Options → "Choose what closing the lid does" → Plugged in: **Do nothing**.)*
* **Prevent sleep when running as a LAN inference server:** Also set AC Sleep timeout to Never (`powercfg /change standby-timeout-ac 0`) and enable a **Battery Charge Threshold (e.g., 60–80%)** in **Lenovo Vantage** so staying plugged in doesn't degrade or swell the battery.

---

## Next Steps (When Picking This Back Up)

1. Install `llama.cpp` CUDA binary and run `llama-bench` on `Qwen3.5-4B` (`Q4_K_M`) and `Gemma 4 E4B` (`Q4_K_M`).
2. Pick one concrete workflow to wire up first:
   * **Coding:** `Qwen2.5-Coder-3B` FIM server + IDE extension.
   * **Docs/Notes:** `GLM-OCR` + `Qwen3.5-4B` local PDF/screenshot-to-Markdown pipeline.
   * **Voice:** `Parakeet TDT 0.6B` (or `Nemotron 3.5 ASR`) + `Kokoro-82M` dictation/transcription tool.
