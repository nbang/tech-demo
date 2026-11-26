# Hướng dẫn ocr-bench — benchmark OCR / bóc tách tài liệu mã nguồn mở

`ocr-bench` trả lời một câu hỏi cụ thể: **engine OCR mã nguồn mở nào nên dùng để đọc tài
liệu của bạn?** Nó chấm điểm mười ba engine trên **cùng một tập trang thật**, đối chiếu
với **chú thích do người gán nhãn**, rồi chỉ ra từng engine mạnh ở đâu và yếu ở đâu.

Đọc một tài liệu không phải là *một* kỹ năng. Chép lại văn bản, dựng lại bảng, nhận dạng
công thức và bám đúng thứ tự đọc là **bốn bài toán khác nhau** — engine thắng ở mặt này
thường thua ở mặt khác. Vì vậy chúng được đo **riêng**, không gộp thành một con số duy nhất.

## Ý tưởng

```
                   Trang OmniDocBench            chú thích của người cho trang đó
                   (sách / báo / đề thi /   ┌────────────────────────────────────┐
                    slide / ghi chép tay)   │ khối văn bản + thứ tự đọc          │
                            │               │ bảng dạng HTML                     │
                            │               │ công thức dạng LaTeX               │
                            ▼               └────────────────────────────────────┘
      ┌─────────────────────────────────────┐               │
      │  engine.read(trang)                 │               │
      │                                     │               │
      │  remote: DeepSeek · GLM · Paddle…   │               │
      │      1 ảnh → 1 lần gọi /v1          │               │
      │  local:  PP-Structure · RapidOCR…   │               │
      │      không cần GPU, không cần server│               │
      └─────────────────────────────────────┘               │
                            │                               │
                            ▼                               ▼
             văn bản · bảng · công thức  ───▶  chuẩn hóa cả hai phía, rồi:
                                               ┌──────────────────────────────┐
                                               │ văn bản  → khoảng cách sửa ↓ │
                                               │ bảng     → TEDS            ↑ │
                                               │ công thức→ so LaTeX        ↑ │
                                               │ thứ tự   → Kendall tau     ↓ │
                                               └──────────────────────────────┘
                                                             │
                                       bảng xếp hạng + phân tích theo loại
                                       tài liệu và ngôn ngữ + CSV từng trang
```

Tất cả dùng chung **một giao diện** — `read(ảnh) → văn bản, bảng, công thức` — nên một mô
hình 0.9B trên máy GPU và một binary C++ từ năm 1985 trên laptop của bạn được chấm bằng
**đúng cùng một đoạn code**.

## Các engine

| key | chạy ở đâu | loại | là gì |
|---|---|---|---|
| `deepseek-ocr` | remote | VLM 3B | DeepSeek-OCR-2 — markdown có grounding, trả kèm box `<\|ref\|>`/`<\|det\|>` |
| `unlimited-ocr` | remote | VLM 3B | **Unlimited-OCR-2** của Baidu (MIT) — cùng dòng với DeepSeek-OCR, dùng sparse sliding-window attention; cần bản SGLang vá của Baidu |
| `glm-ocr` | remote | VLM 0.9B | **GLM-OCR** của Zhipu (MIT) — dẫn đầu OmniDocBench v1.5 dù nhỏ hơn 260 lần các VLM lớn |
| `paddleocr-vl` | remote | VLM 0.9B | **PaddleOCR-VL 1.6** của Baidu — chính là VLM lõi của PP-StructureV3 |
| `mineru` | remote | VLM 1.2B | **MinerU2.5** — hai lượt: phân tích bố cục ở ảnh thu nhỏ, rồi nhận dạng ở độ phân giải gốc |
| `dots-ocr` | remote | VLM 1.7B | **dots.ocr** của RedNote — trả về JSON bố cục (bbox + loại + text) |
| `olmocr` | remote | VLM 7B | **olmOCR-2** của AllenAI — markdown kèm YAML front matter |
| `hunyuan-ocr` | remote | VLM 1B | **HunyuanOCR** của Tencent — mạnh với ảnh chụp tài liệu ngoài thực tế |
| `qwen3-vl` | remote | VLM 8B | **Nhóm đối chứng.** VLM tổng quát, không huấn luyện riêng cho OCR — khoảng cách chính là điều đáng xem |
| `*-mlx` (7 engine) | local | VLM 8-bit | Bảy VLM ở trên, chạy trực tiếp trên Apple Silicon qua mlx-vlm — không cần máy GPU. Xem [Chạy các VLM trên Mac](#chạy-các-vlm-trên-mac-mlx) |
| `pp-structure` | local | pipeline | **PP-StructureV3** của PaddleOCR — bố cục + bảng + thứ tự đọc, chạy CPU |
| `rapidocr` | local | ONNX | PP-OCR (detect + recognize) qua ONNX Runtime — chỉ ra dòng chữ; tốt cho một dòng hoặc vùng đã cắt, không dùng cho cả trang |
| `tesseract` | local | cổ điển | Mốc sàn. Vẫn đang chạy trong rất nhiều hệ thống production |

Ba engine `local` có mặt để benchmark **nói được điều gì đó ngay cả khi bạn chưa có máy
GPU**, và để các VLM có một mốc sàn để so. `qwen3-vl` trả lời câu hỏi rất thực tế: *huấn
luyện chuyên cho OCR mang lại thêm bao nhiêu so với một VLM tổng quát tốt?*

## Cài đặt

```bash
cd ocr-bench
python -m venv .venv && source .venv/bin/activate

pip install -e .                  # benchmark + toàn bộ engine remote
pip install -e '.[local]'         # + RapidOCR       (~50MB, chạy được mọi nơi)
pip install -e '.[tesseract]'     # + Tesseract      (thêm: brew install tesseract tesseract-lang)
pip install -e '.[paddle]'        # + PP-StructureV3 (~1GB, kéo theo paddlepaddle)
pip install -e '.[mineru]'        # + client hai lượt của MinerU
pip install -e '.[mlx]'           # + các engine *-mlx trên Apple Silicon (mlx-vlm + mineru-vl-utils)
pip install -e '.[pdf,ui]'        # + pipeline PDF và giao diện web

cp .env.example .env              # rồi điền base URL cho từng mô hình bạn tự host
ocr-bench engines                 # cái gì chạy được ngay, và vì sao cái khác chưa
```

**Không bắt buộc phải có gì cả**: không cần `.env`, các engine local vẫn chạy được.

### Tự host các engine remote

Mỗi mô hình là một tiến trình `vllm serve` riêng, cổng riêng; đặt biến `OCRB_*_BASE_URL`
tương ứng.

```bash
vllm serve zai-org/GLM-OCR --allowed-local-media-path / --port 8001          # OCRB_GLM_BASE_URL
vllm serve PaddlePaddle/PaddleOCR-VL-1.6 --max-model-len 8192 \
           --limit-mm-per-prompt image=1 --port 8002                        # OCRB_PADDLEVL_BASE_URL
vllm serve deepseek-ai/DeepSeek-OCR-2 --trust-remote-code --port 8000       # OCRB_DEEPSEEK_BASE_URL
```

**Unlimited-OCR-2** (`OCRB_UNLIMITED_BASE_URL`) không chạy được bằng vLLM thường. Baidu kèm
một bản SGLang đã vá ngay trong repo mô hình, và cần GPU CUDA (model card thử trên
A800-80GB). Trên máy GPU:

```bash
hf download baidu/Unlimited-OCR-2 --local-dir Unlimited-OCR-2 && cd Unlimited-OCR-2
uv venv --python 3.10 && source .venv/bin/activate
uv pip install wheel/sglang-0.5.20.dev13+g75b9b06b02-py3-none-any.whl pymupdf==1.27.2.2 fastokens==0.3.2
# rồi chạy lệnh `python -m sglang.launch_server … --served-model-name Unlimited-OCR-2
#   --chat-template unlimited-ocr --enable-custom-logit-processor … --port 10000`
# cùng các biến SGLANG_UOCR_*, chép nguyên từ model card.

# In ra bộ chống lặp n-gram rồi dán vào OCRB_UNLIMITED_NGRAM_PROCESSOR:
python -c "from sglang.srt.sampling.custom_logit_processor import DeepseekOCRNoRepeatNGramLogitProcessor as P; print(P.to_str())"
```

Engine gửi đúng request một trang như model card: ảnh trước, rồi đến
`<PAGE><image>Multi page parsing.`, chế độ gundam (cắt ô), cùng `custom_params` của card.
Thiếu bộ chống lặp thì vẫn chạy, nhưng phần note sẽ cảnh báo, vì vòng lặp lặp chữ trên
trang dày sẽ kéo điểm xuống.

Trên Mac, `unlimited-ocr-mlx` chạy bản 8-bit của cộng đồng; xem mục tiếp theo.

Cả hai engine đều đọc định dạng gốc của mô hình, mỗi phần tử bố cục một dòng
`<BLOCK>nhãn[x0, y0, x1, y1]<FORK>nội dung`: khối `table` là HTML, khối `equation` là
`$$…$$`, còn `header`/`footer`/`page_number`/`image` bị bỏ qua, giống dots.ocr.

Engine nào chưa có URL sẽ hiện "no endpoint" và bị **bỏ qua kèm lý do** — một lần chạy
không bao giờ fail chỉ vì bạn chưa host đủ mô hình.

### Chạy các VLM trên Mac (MLX)

Các engine `*-mlx` chạy cùng mô hình, cùng prompt và cùng bộ phân tích kết quả như các
engine remote, nhưng chạy ngay trong tiến trình qua
[mlx-vlm](https://github.com/Blaizzy/mlx-vlm) ≥ 0.8.0, với trọng số 8-bit. Đây là engine
local nên chạy từng trang một.

| engine | mô hình (bản mới nhất) | tham số | cỡ | bản 8-bit |
|---|---|---|---|---|
| `hunyuan-ocr-mlx` | HunyuanOCR-1.5 | 1.00B | XS | tự chuyển đổi (dùng script) |
| `paddleocr-vl-mlx` | PaddleOCR-VL-1.6 | 0.96B | XS | tự chuyển đổi |
| `glm-ocr-mlx` | GLM-OCR | 1.11B | S | `mlx-community/GLM-OCR-8bit` |
| `mineru-mlx` | MinerU2.5-Pro-2605 | 1.16B | S | tự chuyển đổi |
| `dots-ocr-mlx` | dots.ocr | 3.04B | M | `mlx-community/dots.ocr-8bit` |
| `unlimited-ocr-mlx` | Unlimited-OCR-2 | 3.34B | M | `mlx-community/Unlimited-OCR-2-8bit` |
| `deepseek-ocr-mlx` | DeepSeek-OCR-2 | 3.39B | M | `mlx-community/DeepSeek-OCR-2-8bit` |

Ba mô hình chưa có bản 8-bit trên mlx-community, nên bạn chuyển đổi một lần vào thư mục
`models/` (đã có trong .gitignore). Đó cũng là nơi các engine tìm mô hình:

```bash
.venv/bin/python -m mlx_vlm.convert --hf-path PaddlePaddle/PaddleOCR-VL-1.6 -q --q-bits 8 --mlx-path models/PaddleOCR-VL-1.6-8bit
.venv/bin/python -m mlx_vlm.convert --hf-path opendatalab/MinerU2.5-Pro-2605-1.2B -q --q-bits 8 --mlx-path models/MinerU2.5-Pro-2605-8bit
.venv/bin/python scripts/convert_hunyuan15.py          # → models/HunyuanOCR-1.5-8bit
```

HunyuanOCR phải chuyển đổi bằng script: thư mục gốc của repo giờ là HunyuanOCR-1.5 (bản
1.0 đã chuyển vào `v1.0/`), và lệnh `mlx_vlm.convert` thông thường bị lỗi trên mlx-vlm
0.8.0. Script đổi tên `model_type` của phần vision, bỏ `lm_head` bị trùng (giống hệt từng
byte với embedding dùng chung), rồi khôi phục khối quantization và chat template mà bộ
chuyển đổi làm mất. Thiếu chat template thì mô hình vẫn nạp được nhưng sinh ra chữ vô nghĩa.

Ba bản này giữ một số lớp ở bf16, nên trung bình mỗi trọng số tốn hơn 8 bit: PaddleOCR-VL
9.6, HunyuanOCR-1.5 11.9 và MinerU 12.8. Cột precision trong báo cáo có ghi rõ điều này.

Muốn dùng bản khác, ví dụ bản bf16 để so với 8-bit, hãy đặt `OCRB_<KEY>_MLX_MODEL`. Các
`KEY` gồm `UNLIMITED`, `DEEPSEEK`, `GLM`, `DOTS`, `PADDLEVL`, `HUNYUAN` và `MINERU`.

Lưu ý:
- Đây là bản port của cộng đồng, không phải runtime chính thức của các hãng. Ví dụ,
  `unlimited-ocr-mlx` không có bộ chống lặp của Baidu, còn `mineru-mlx` chạy client hai
  lượt của chính opendatalab trên backend MLX.
- Các engine chạy trong tiến trình vì `mlx_vlm.server` 0.8.0 lỗi với request có ảnh của
  một số mô hình này ("There is no Stream(gpu, …) in current thread").
- Extra `[mlx]` của mineru-vl-utils khoá `mlx-vlm<0.8.0`, nên extra `[mlx]` ở đây chỉ cài
  gói gốc và dùng mlx-vlm 0.8.0.

Báo cáo mở đầu bằng bảng **Summary** cho từng engine:
- nhóm cỡ: XXS < 0.1B, XS < 1B, S 1–3B, M 3–10B
- số tham số và độ chính xác của trọng số
- số giây mỗi trang
- tỉ lệ đọc đúng theo từng ngôn ngữ: 100 × (1 − khoảng cách chỉnh sửa) trên phần chữ
- điểm tổng
- mức chênh so với `tesseract`, mốc cơ sở

Mỗi mô hình tải về khá nặng. Nếu mạng chậm, hãy đặt `HF_HUB_DISABLE_XET=1`: trên một mạng
đã thử, giao thức Xet của Hugging Face đứng hẳn, còn HTTP thường vẫn chạy khoảng 0.7 MB/s.

## Cách dùng

```bash
ocr-bench engines                                   # danh sách + trạng thái sẵn sàng
ocr-bench download -n 20                            # tải sẵn 20 trang + chú thích

ocr-bench run --engines ready -n 20                 # chạy mọi thứ đang sẵn sàng
ocr-bench run --engines glm-ocr,paddleocr-vl,rapidocr -n 50 -o results/run.json --csv results/run.csv
ocr-bench run --lang zh -n 30                       # chỉ trang tiếng Trung
ocr-bench run --subset table_hard -n 30             # lát cắt bảng khó
ocr-bench run --dataset omniai -n 20                # thêm trục trích xuất JSON (KIE)
ocr-bench run --workers 1                           # đo độ trễ sạch, không xếp hàng

ocr-bench report results/run.json --csv out.csv     # vẽ lại bảng từ kết quả đã lưu
ocr-bench read trang.png --engine glm-ocr           # 1 trang, 1 engine — xem output
ocr-bench read trang.png --engine dots-ocr --raw    # xem nguyên văn trả lời, trước khi parse
```

Một lần chạy thật, hai engine local trên 8 trang — chú ý rằng **số trung bình che mất
phần thú vị**, nằm ở bảng phân tích:

```
| engine      | overall ↑ | text NED ↓ | s/trang |
|-------------|-----------|------------|---------|
| `tesseract` | 47.9      | 0.521      | 7.85    |
| `rapidocr`  | 44.8      | 0.552      | 3.28    |

Theo ngôn ngữ (overall)
| engine      | english | simplified_chinese |
| `tesseract` | 75.3    | 31.4               |
| `rapidocr`  | 56.0    | 38.1               |
```

Tesseract hơn hẳn ở tiếng Anh nhưng thua rõ ở tiếng Trung, còn RapidOCR **nhanh gấp
2.4 lần**. Cả hai đều sụp đổ với báo (7/100) — bố cục nhiều cột đúng là thứ OCR mức dòng
không làm được, và đúng là thứ các VLM tài liệu sinh ra để giải quyết.

**Chỉ dùng RapidOCR để nhận dạng một dòng chữ hoặc một vùng đã cắt sẵn, không dùng cho
cả trang.** Nó đọc từng dòng tốt. Với cả trang, nó không có thứ tự đọc, nên các cột bị
xen lẫn, và bộ nhận dạng `ch` mặc định hay làm mất khoảng trắng giữa các từ tiếng Anh. Tài
liệu của RapidAI không công bố độ chính xác ở mức trang. Mọi con số đẹp bạn thấy về PP-OCR
đều là điểm nhận dạng từng dòng, thứ mà benchmark này không đo. Trong lần chạy 9 engine
trên M4, nó là engine duy nhất dưới Tesseract (tổng 49.2 so với 54.0), dù nhanh nhất
(1.2 s/trang).

## Dữ liệu

| `--dataset` | số trang | thêm được gì |
|---|---|---|
| `omnidocbench` (mặc định) | 981 + các lát cắt khó | Tập mà hầu hết điểm số công bố đều quy chiếu về. Sách, báo, đề thi, slide, ghi chép tay thật — chú thích từng khối: văn bản, bảng HTML, công thức LaTeX, thứ tự đọc. |
| `omniai` | 23 | Nhỏ, nhanh, và có sẵn **JSON schema + JSON kỳ vọng** mỗi trang, nên chấm được cả trích xuất có cấu trúc chứ không chỉ chép lại. |

Chỉ những trang bạn thực sự lấy mẫu mới được tải về. File chú thích của OmniDocBench
(~42 MB) tải **một lần** rồi cache; sau đó `-n 20` chỉ kéo về 20 ảnh, không phải cả kho.

Việc lấy mẫu là **tất định** và **phân tầng theo loại tài liệu**: `-n 20` sẽ trải đều
sách / slide / báo / ghi chép thay vì trả về 20 trang của cùng một cuốn sách — và cho ra
**đúng 20 trang đó trên mọi máy**.

Lọc thêm bằng `--lang en|zh|zh-tw|mixed` và
`--subset v1.5|equation_hard|layout_hard|table_hard|all`.

## Các chỉ số

| chỉ số | đo cái gì | tốt là |
|---|---|---|
| **text NED** | khoảng cách sửa chuẩn hóa trên phần văn bản | 0.0 |
| **table TEDS** | độ tương đồng cây — *cả* nội dung ô *lẫn* cấu trúc hàng/cột | 1.0 |
| **formula** | khoảng cách sửa trên LaTeX đã chuẩn hóa | 1.0 |
| **order error** | khoảng cách Kendall-tau giữa thứ tự đọc chuẩn và thứ tự engine xuất ra | 0.0 |
| **JSON accuracy** | tỉ lệ trường khớp khi trích xuất theo schema (`omniai`) | 1.0 |
| **overall** | trung bình của (1 − text NED), TEDS và formula, ×100 | 100 |

So sánh công bằng **chủ yếu là bài toán chuẩn hóa**, và đó là nơi tốn nhiều công nhất.
Cả bản chuẩn lẫn bản dự đoán được xử lý **giống hệt nhau**: bỏ cú pháp markdown, chuẩn
hóa Unicode NFKC, thống nhất dấu nháy, bỏ phân biệt hoa thường, và **xóa khoảng trắng
giữa các ký tự CJK** — vì tiếng Trung không phân tách bằng dấu cách, việc mô hình có
chèn dấu cách hay không **không phải lỗi đọc**. Xem [ocr_bench/metrics.py](../ocr_bench/metrics.py).

Hai chi tiết nếu bỏ qua sẽ làm lệch kết quả một cách âm thầm:

- **Bảng và công thức được tách khỏi phần văn bản trước khi chấm text**, ở *cả hai phía*.
  Chú thích gốc để chúng thành hạng mục riêng, nên nếu để nguyên HTML bảng trong phần văn
  bản của mô hình thì sẽ tính thêm những ký tự mà bản chuẩn không hề có — **phạt đúng
  những mô hình đã xuất bảng chuẩn chỉnh nhất**.
- **Engine chỉ bị chấm trên thứ nó tuyên bố làm được.** RapidOCR và Tesseract không có
  khái niệm "bảng", nên cột bảng hiện `—` chứ không phải `0.0`. Cho 0 điểm đồng nghĩa với
  "đã thử và làm sai". Trích xuất theo schema cũng vậy: engine không có chế độ đó thì
  không bị hỏi, và không bị chấm.

### Vì sao số ở đây khác số đã công bố

Các con số này so sánh được **giữa những engine chạy trong cùng lần chạy này**, và **không
phải** bản tái lập điểm số leaderboard. Ba khác biệt có chủ ý, đều do một lý do: câu trả
lời từ `/v1/chat/completions` không kèm bounding box.

1. **Công thức** chấm bằng khoảng cách sửa trên LaTeX, không dùng CDM (vốn render cả hai
   công thức rồi so bằng thị giác). Khác biệt thuần định dạng đã được chuẩn hóa bớt,
   nhưng cách này vẫn khắt khe hơn CDM.
2. **Bảng và công thức** được ghép cặp với bản chuẩn theo *độ tương đồng tốt nhất* thay
   vì theo chồng lấp box; **thứ tự đọc** là chỉ số thay thế kiểu Kendall-tau, dựa trên vị
   trí xuất hiện của từng khối trong output.
3. **Mỗi mô hình nhận nguyên một trang trong một lần gọi.** Đây là điểm cần nói thẳng:
   một số mô hình ở dạng thô là bộ nhận dạng **mức phần tử**, và điểm công bố của chúng
   đến từ một SDK chạy phát hiện bố cục trước, rồi gọi mô hình cho *từng vùng*.
   **PaddleOCR-VL và GLM-OCR sẽ đạt điểm thấp hơn số đã công bố khi chạy ở đây.** Bóc
   tách nguyên trang trong một lần gọi là bài toán *khó hơn* bài toán mà leaderboard đo —
   nhưng cũng là cách đa số người dùng thực sự gọi các mô hình này. Mỗi engine bị ảnh
   hưởng đều ghi rõ trong `note`, và `note` được in kèm kết quả.

Mỗi engine được nhắc bằng **prompt chính thức của riêng nó** — `OCR:` cho PaddleOCR-VL,
`Text Recognition:` cho GLM-OCR, prompt layout-JSON cho dots.ocr… trích nguyên từ model
card, xem [backends/remote.py](../ocr_bench/backends/remote.py). Đưa một prompt chung
chung kiểu "convert this to markdown" cho mô hình vốn được huấn luyện để đáp `OCR:` thì
sẽ đo **độ lệch prompt**, không phải chất lượng OCR. Tham số decoding dùng chung cho mọi
engine, để phép so sánh không vô tình đo hai mức temperature khác nhau.

## Kèm theo: `pdf2md`

Pipeline PDF mà dự án này lớn lên từ đó, giữ nguyên. Nó đọc **lớp text nhúng** của PDF
ngay tại máy bằng [pdf-inspector](https://github.com/firecrawl/pdf-inspector) — đúng ký
tự tác giả gõ, tính bằng mili-giây, không cần GPU — và **chỉ tiêu GPU cho những trang
không có lớp text**. Một báo cáo born-digital chuyển đổi trong ~15 ms mà không đụng tới
GPU; bản scan của cùng tài liệu đó thì đi qua mô hình; PDF hỗn hợp được xử lý đúng cách
cho từng trang trong một lượt.

```bash
pip install -e '.[pdf]'
ocr-bench inspect examples/invoice-mixed.pdf     # trang nào sẽ cần OCR — miễn phí
ocr-bench pdf2md  examples/invoice-mixed.pdf -o out.md
ocr-bench pdf2md  report.pdf --strategy native   # tuyệt đối không gọi GPU
ocr-bench ui                                     # Gradio: tab PDF + tab ảnh
```

`pdf2md` trả về mã thoát **1** nếu có trang nào không đọc được, nhưng **vẫn ghi ra những
trang đã chuyển đổi thành công** — một trang lỗi trong bản scan 200 trang không nên vứt
đi 199 trang còn lại, nhưng script cũng không nên âm thầm xuất file markdown bị thủng.

## Lưu ý / giả định

- **`-n` nhỏ chỉ là phép thử nhanh, không phải kết luận.** 20 trang trải trên 10 loại tài
  liệu nghĩa là chỉ ~3 trang báo. Hãy dùng `-n 100+` trước khi tin vào chênh lệch vài
  điểm, và **đọc bảng phân tích theo loại tài liệu** thay vì nhìn con số trung bình.
- Một trang lỗi không làm hỏng cả lần chạy — lỗi được đếm theo từng engine và in kèm lý
  do. Lệnh trích xuất JSON thất bại **không** hủy trang đã chép thành công.
- Mỗi engine được **chạy nóng một trang không tính giờ** trước khi bấm giờ, để thời gian
  nạp mô hình không bị tính vào trang chạy đầu tiên.
- Engine remote chạy song song `--workers` trang; engine local **luôn chạy tuần tự từng
  trang**, vì chạy song song tác vụ nặng CPU chỉ đo được sự tranh chấp tài nguyên. Khi
  `--workers > 1`, `s/trang` **bao gồm cả thời gian xếp hàng ở server**.
- Độ trễ là độ trễ **của bạn**: số local là CPU máy bạn, số remote gồm cả mạng và cách
  bạn khởi động vLLM. Đây không phải chỉ số nội tại của mô hình.
- Thêm một engine mới = viết một subclass với tên, prompt và khóa endpoint — xem cuối file
  [backends/remote.py](../ocr_bench/backends/remote.py).
