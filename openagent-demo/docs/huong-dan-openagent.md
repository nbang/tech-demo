# Hướng dẫn: Tìm hiểu OpenAgent qua demo "Meridian Ops Desk"

Chào bạn! Đây là bài hướng dẫn đi kèm demo `openagent-demo` — một chuyến tham quan có
kiểm chứng vào [**OpenAgent**](https://github.com/the-open-agent/openagent), nền tảng
trợ lý AI mã nguồn mở tự host, kết hợp **LLM + RAG + agent loop** trong một file thực thi
duy nhất.

Điểm khác biệt của demo này: toàn bộ được thực hiện **chỉ qua REST API** của OpenAgent —
không click chuột trên giao diện admin, không mock dữ liệu. Chúng ta sẽ dựng một agent
tên *Meridian Ops Desk* (trợ lý vận hành cho một công ty giao nhận vận tải giả định) rồi
lần lượt "bóc" từng trụ cột của nền tảng.

Demo được xây dựng và kiểm chứng trên bản phát hành **v2.85.0** (ngày 2026-07-25), bao gồm
cả hai tính năng mới nhất của sản phẩm: **tool permission guard** (v2.84.0) và lớp **quản
lý policy** đi kèm (v2.85.0).

> ⚠️ **Cẩn thận với số phiên bản trong mã nguồn.** File `routers/router.go` khai báo
> `@APIVersion 1.70.0` trong annotation Swagger — con số này đã lạc hậu khoảng một trăm bản
> phát hành. Đúng tại commit đó, release thực tế là **v2.85.0**. Hãy đọc release tag trên
> GitHub, đừng tin annotation. (Chính bản đầu của tài liệu này đã ghi nhầm vì lý do đó.)

## 1. OpenAgent là gì, và khác gì so với việc tự viết một agent?

Khi tự xây agent bằng LangChain / LangChain4j, bạn viết code cho *từng* mảnh: gọi model,
chia chunk tài liệu, sinh embedding, tìm kiếm vector, khai báo tool, ghi log chi phí…

OpenAgent đóng gói sẵn tất cả những mảnh đó thành **thực thể có thể quản trị qua API và
giao diện web**:

| Bạn cần gì | Trong OpenAgent là gì |
|---|---|
| Kết nối model (30+ nhà cung cấp) | `Provider` với `category: "Model"` |
| Model sinh embedding | `Provider` với `category: "Embedding"` |
| Kho tri thức (RAG) | `File` + `Vector` gắn với một Store |
| Công cụ cho agent | `Tool` (web_search, shell, office, browser…) |
| Kỹ năng dạng tài liệu | `Skill` (chuẩn `SKILL.md` như Claude Code) |
| Máy chủ MCP bên ngoài | `Server` |
| Bản thân con agent | **`Store`** |
| Hội thoại & tin nhắn | `Chat` / `Message` |
| Nhật ký kiểm toán, thống kê chi phí | `Record` / `Usage` |

## 2. Ý tưởng quan trọng nhất: "Store" chính là agent

Nghe tên `Store` rất dễ tưởng đây chỉ là "kho tài liệu". Thực tế **`Store` là con agent**:
nó gom model, embedding, kho tri thức, danh sách tool được phép, tập skill, máy chủ MCP và
system prompt vào một thực thể duy nhất. Giao diện admin cũng phục vụ nó tại đường dẫn
`/agents/<owner>/<name>`.

```text
   POST /api/add-store
   ┌──────────────────────────────────────────────────────────┐
   │  Store "demo-meridian-desk"  ← chính là agent             │
   │    modelProvider     → endpoint tương thích OpenAI        │
   │    embeddingProvider → endpoint /v1/embeddings            │
   │    tools[]           → time, web_search, web_fetch,       │
   │                        shell, office   (danh sách cho phép)│
   │    skills[]          → meridian-postmortem                │
   │    mcpServer         → Meridian shipment MCP              │
   │    prompt            → quy định nội bộ của "quầy trực"    │
   │    externalApiKey    → biến agent thành endpoint OpenAI    │
   └──────────────────────────────────────────────────────────┘
                              │
   POST /api/add-message  ────┤   (OpenAgent tự tạo sẵn tin nhắn AI rỗng)
   GET  /api/get-message-answer  ── SSE ──┘
        status · vector · tool-start · tool-delta · tool · search · message · end
```

Một lượt hỏi đáp chỉ gồm **ba lệnh gọi**: tạo hội thoại (`add-chat`), gửi câu hỏi
(`add-message` — OpenAgent tự sinh tin nhắn trả lời rỗng), rồi mở luồng SSE
(`get-message-answer`) để "xem" agent làm việc.

## 3. Tám màn của demo

| Màn | Lệnh | Minh hoạ điều gì |
|---|---|---|
| 0 | `provision` | Dựng agent từ số 0: provider, tool, skill, MCP server, tool policy, store |
| 1a | `ingest` | Nạp tri thức: upload → chia chunk → sinh embedding, mỗi chunk là một `Vector` |
| 1b | `rag` | Truy hồi trước khi sinh: in ra đúng các đoạn được lấy kèm điểm cosine |
| 2 | `tools` | Vòng lặp tool tự động: tìm kiếm web thật + tính toán thời gian, thấy rõ từng lời gọi |
| 3 | `skill` | Skill là "tiết lộ dần": prompt chỉ chứa mô tả, phần thân được nạp qua `load_skill` |
| 4 | `mcp` | MCP qua StreamableHTTP, dùng máy chủ MCP đi kèm demo với dữ liệu model không thể biết |
| 5 | `api` | Chính agent đó trở thành **endpoint OpenAI**, gọi bằng SDK `openai` chuẩn |
| 6 | `guardrails` | **Tool permission guard** (v2.84.0) + lớp policy (v2.85.0), và hai cơ chế thực sự có hiệu lực hôm nay |
| 7 | `observe` | Thống kê dùng, nhật ký kiểm toán, snapshot file — nền tảng tự ghi |
| 8 | `hub` | **Agent Hub** (v2.66 → v2.85): vòng đời publish, star/watch/fork, issue + bình luận, bộ Insights, chấm điểm bảo mật, hộp thư thông báo |

Chạy `openagent-demo tour` để đi hết một lượt, `openagent-demo reset` để xoá sạch.

## 4. Chuẩn bị và chạy

Trước tiên cần một **instance OpenAgent đang chạy**. Nó là một file binary duy nhất và tự
động rơi về SQLite nếu không thấy MySQL, nên không cần cài database:

```bash
curl -fsSL https://raw.githubusercontent.com/the-open-agent/openagent/master/scripts/install.sh | bash
# hoặc build từ nguồn: go build && ./openagent
# hoặc: docker-compose up
```

Instance lắng nghe ở cổng **14000**, tài khoản mặc định **admin / 123**.

Sau đó cài demo:

```bash
cd openagent-demo
python -m venv .venv && source .venv/bin/activate
pip install -e '.[mcp]'      # phần [mcp] là máy chủ MCP dùng cho màn 4
cp .env.example .env         # trỏ tới instance và các model của bạn
```

Trong `.env`, hai thứ cần chú ý:

```bash
# Model để agent "suy nghĩ" — endpoint nào nói được giao thức OpenAI đều dùng được
OPENAI_BASE_URL=https://integrate.api.nvidia.com/v1
OPENAI_MODEL=nvidia/gemma4:31b
OPENAI_API_KEY=nvapi-...

# Model sinh embedding cho kho tri thức
EMBEDDING_BASE_URL=http://localhost:11434/v1
EMBEDDING_MODEL=nomic-embed-text
```

> Hãy chọn model **instruct có khả năng gọi tool (function calling) tốt**, vì gần như toàn
> bộ demo là các lời gọi tool. Model nhỏ thường gọi tool xong rồi… dừng luôn, không viết
> câu trả lời cuối (xem mục 8).

Rồi chạy:

```bash
openagent-demo check         # kiểm tra kết nối, liệt kê tool/skill có sẵn
openagent-demo provision     # màn 0
openagent-demo ingest        # màn 1a
openagent-demo rag           # màn 1b
openagent-demo tools         # màn 2

openagent-demo mcp-serve     # màn 4 — mở ở cửa sổ terminal thứ hai
openagent-demo mcp           # màn 4 — đồng bộ tool rồi sử dụng

openagent-demo skill         # màn 3
openagent-demo api           # màn 5
openagent-demo guardrails    # màn 6
openagent-demo observe       # màn 7
openagent-demo hub           # màn 8
```

## 5. RAG: nhìn thấy phần "truy hồi", không chỉ tin là có

Nhiều demo RAG chỉ đưa ra câu trả lời và mong bạn tin rằng nó đã tra tài liệu. Ở đây,
frame SSE tên `vector` trả về danh sách `(vector, score)`; demo gọi thêm `get-vector` để
lấy nội dung từng chunk, nên bạn đọc được **chính xác** thứ đã nạp vào prompt:

```text
   · Preparing
   · Searching knowledge base
   · Generating answer with Meridian brain
   ⌕ 6 chunk(s) retrieved

  knowledge retrieved (6 chunk(s), cosine similarity):
    score | file                                 | chunk
    ------+--------------------------------------+------------------------------------
    0.709 | file_9tqw0r/meridian-ops-handbook.md | # Meridian Freight — Operations …
    0.687 | file_9tqw0r/meridian-ops-handbook.md | # Meridian Freight — Operations …

  answer:
    **Escalation Tier: T4** — Mục 2: quá 24 giờ trễ sẽ kích hoạt T4, báo ngay cho
    regional ops manager + VP Operations
    **Refund: Có** — Mục 3: INC-41 (Mis-sort at hub) thuộc nhóm auto-refund

  accounting: 1535 tokens, 0.000374 USD
```

Các ngưỡng T1–T4, mã sự cố `INC-41`, chính sách hoàn tiền… **chỉ tồn tại** trong
`examples/meridian-ops-handbook.md`. Vì thế câu trả lời đúng chính là bằng chứng việc truy
hồi đã diễn ra, không phải model "nhớ" sẵn.

Một chi tiết hay: file `.md` luôn được chia bằng bộ tách **Markdown** theo tiêu đề, nên mỗi
chunk mang theo "đường dẫn tiêu đề" (`# Sổ tay > ## 2. Escalation matrix`) — giúp điểm
tương đồng chính xác hơn nhiều so với cắt theo số ký tự.

## 6. Vòng lặp tool và MCP: agent tự thuật lại công việc

Ở màn 2 và màn 4, các frame `tool-start` / `tool-delta` / `tool` cho bạn tên tool, tham số
và giá trị trả về của **từng** lời gọi:

```text
   ⟳ demo-meridian-mcp__sla_breaches
   ✓ demo-meridian-mcp__sla_breaches({"region": "emea"}) → {"count": 2, "shipments": [{"tracking_id": "MRD-40118", …
   ⟳ demo-meridian-mcp__shipment_status
   ✓ demo-meridian-mcp__shipment_status({"tracking_id": "MRD-40118"}) → {"status": "held", "hours_late": 31, …
```

Máy chủ MCP đi kèm demo (`openagent-demo mcp-serve`) phục vụ dữ liệu lô hàng "nội bộ" —
thứ mà không model nào có thể suy ra được. Đó đúng là lý do MCP tồn tại: nối agent với dữ
liệu riêng của tổ chức.

Cũng để ý: kết quả tìm kiếm web được OpenAgent bọc trong nhãn
`[Untrusted web_search content]`. Đây là cơ chế **chống prompt injection** có sẵn của nền
tảng — nội dung ngoài internet được đánh dấu là không đáng tin trước khi đưa vào prompt.

## 7. Skill: cơ chế "tiết lộ dần"

`Skill` trong OpenAgent dùng đúng định dạng `SKILL.md` (frontmatter YAML + phần thân) quen
thuộc với người dùng Claude Code. Cách hoạt động rất tiết kiệm token:

1. Trong system prompt, agent chỉ nhận được **danh mục**: tên skill + mô tả một dòng.
2. Khi thấy một skill có liên quan, model gọi tool `load_skill` để lấy **toàn bộ** nội dung.

Nhờ vậy bạn có thể gắn hàng chục skill vào một agent mà prompt không phình ra. Màn 3 in ra
dòng `load_skill called: yes` để bạn thấy cơ chế này thực sự chạy — và bản postmortem sinh
ra tuân thủ đúng khuôn mẫu 7 mục trong
`examples/skills/meridian-postmortem/SKILL.md`.

## 8. Những điều rút ra khi đấu nối thật (rất đáng đọc)

Đây là các hành vi của **v2.85.0** đã tốn thời gian để tìm ra, ghi lại để bạn không phải
dò lại:

| Hành vi | Hệ quả |
|---|---|
| Provider có `clientSecret` **rỗng bị từ chối**, kể cả khi endpoint không cần key | Nếu để trống key embedding, mọi lượt trả lời sẽ âm thầm báo *"No embedding model configured"* và trả lời **không dùng kho tri thức**. Demo luôn gửi một giá trị giữ chỗ. |
| Lúc truy vấn, embedding provider được lấy từ **store mặc định**, không phải store của hội thoại | Demo buộc phải đặt `isDefault: true` cho agent, nếu không RAG không bao giờ chạy. |
| `get-store` trả về `fileTree` được tính động, mà `update-store` **không nhận** | Gửi lại nguyên bản sẽ lỗi *"Not supported multiple primary keys"*. Mọi thao tác đọc-sửa-ghi trên Store phải bỏ field này. |
| Store trỏ tới **MCP server không kết nối được sẽ làm hỏng mọi lượt hỏi** | Demo chỉ gắn MCP sau khi `test-mcp-server` thành công, và tự tháo ra khi thất bại. |
| `test-mcp-server` **thực sự gọi một tool**, `testContent` phải là `{"tool": …, "arguments": …}` | Để rỗng sẽ lỗi *"invalid MCP test JSON"*. Bù lại, phép thử là một vòng round-trip thật. |
| `/api/v1/chat/completions` với key của store chạy prompt + tool + MCP nhưng **không truy hồi tri thức** | Muốn RAG thì phải dùng `get-message-answer`. Endpoint OpenAI **không** thay thế được nó. |
| `get-usages` cần tham số **`selectedUser`**, chuỗi số liệu là **luỹ tiến**, và `price` bị **làm tròn tới cent** | Thiếu `selectedUser` thì mọi dòng bằng 0; lưu lượng nhỏ hơn 1 cent hiện `0.00` dù giá từng tin nhắn vẫn chính xác. |
| Nhật ký kiểm toán thuộc **tổ chức của người đăng nhập** (`basic` với login nội bộ), và chỉ ghi các lệnh **ghi** (POST) | Lọc `get-records` theo owner của thực thể (`admin`) sẽ ra rỗng. |
| Engine `guard` và `ToolPolicy` đều hoàn chỉnh nhưng **chưa nối vào nhau**: không nơi nào dựng `guard.Request` hay gọi `Check()` trong luồng gọi tool | Rule là thật, được validate, hiển thị được — nhưng chưa chặn được tool đang chạy. Xem mục 9. |
| `store` của issue phải là id đầy đủ `owner/name`, và `add-issue` **ghi đè cả `owner` lẫn `name`** | Gửi tên store trần sẽ bị từ chối; phải tìm lại row theo title, và đó cũng là cách lấy được khoá để bình luận. |
| Bình luận dùng `targetType` + `targetKey` (`"agenthub"` + `"<owner>/<store>"`, hoặc `"issue"` + `"<owner>/<issue>"`) | Không có trường `store`/`author`/`text`; nội dung là `content`, phân luồng dùng `parentOwner`/`rootOwner`. |
| `toggle-store-favorite` là **toggle** | Chạy lại lần hai sẽ âm thầm bỏ sao. Hãy đọc `get-store-favorite-status` trước rồi mới quyết định có gọi hay không. |
| `fork-store` từ chối fork agent do chính bạn sở hữu | Demo một tài khoản không thể minh hoạ trọn vẹn việc fork — và nó nói thẳng điều đó thay vì giả lập. |
| Mỗi lần `upload-file` sinh một khoá lưu trữ ngẫu nhiên mới | Nạp lại cùng tài liệu sẽ **nhân đôi** chunk; demo xoá bản cũ trước (`delete-file` xoá kèm vector của file đó). |
| `refresh-store-vectors` quét **gốc của storage provider**, không phải riêng file của store | Trên local filesystem dùng chung, nó embedding cả file không liên quan. Dùng `refresh-file-vectors` cho từng file sẽ chính xác hơn. |

Và một điều **không phải lỗi**: model instruct nhỏ thường gọi tool, đọc kết quả, rồi kết
thúc mà không viết câu trả lời cuối. Trace vẫn đầy đủ, chỉ phần answer trống. Demo nói rõ
điều này thay vì in một dòng trống khó hiểu.

## 9. Tool permission guard — tính năng mới nhất của sản phẩm

Đây là phần đáng chú ý nhất của hai bản phát hành gần nhất:

- **v2.84.0** thêm gói `guard/`: một **engine phân quyền độc lập, không phụ thuộc host**
  (không import `object`/`model`/`beego`, để agent khác cũng dùng lại được). Nó nhận
  `Request{Subject, Tool, Category, Resource}` và trả về `Decision{Effect, Reason, Rule}`.
- **v2.85.0** thêm thực thể `ToolPolicy`: nguồn rule lưu trong DB, kèm API CRUD và trang
  quản trị.

Mô hình rule rất đáng học, kể cả khi bạn tự viết agent:

| Thành phần | Ý nghĩa |
|---|---|
| `Effect` | `allow` / `ask` / `deny` |
| `Category` | Lớp năng lực: `read`, `write`, `exec`, `network`, `sensitive`, `unknown` — cho phép viết rule "cấm mọi thứ thuộc lớp exec" mà không cần liệt kê từng tool |
| `Resource` | **Một** tham số nhạy cảm nhất của lời gọi, do host tự chọn theo từng tool: câu lệnh shell, đường dẫn file, hay hostname của URL |
| `Subject` | Danh tính người gọi, **có kế thừa vai trò** (dùng Casbin) |
| `Priority` | Rule ưu tiên cao nhất thắng; hoà thì `deny` > `ask` > `allow` |
| `Approver` | Interface do host cài đặt để xử lý `ask` — engine cố ý không biết bạn hỏi người dùng bằng cách nào (SSE, webhook, hay tự từ chối khi chạy headless) |

Màn 6 in ra các rule theo đúng thứ tự phân giải, rồi cho thấy chúng **có nghĩa gì** với ba
lời gọi cụ thể:

```text
    subject | tool       | resource        | → effect | matched rule
    --------+------------+-----------------+----------+---------------------------
    admin   | shell      | ls -la /var/log | ask      | …-policy-ask-exec
    admin   | shell      | rm -rf /var/log | deny     | …-policy-deny-destructive
    admin   | web_search | duckduckgo.com  | allow    | …-policy-allow-baseline
```

Và chứng minh rằng "từ vựng" của engine **được kiểm tra ngay lúc ghi** — thử lưu một rule
với effect vô nghĩa:

```text
     stored a rule with effect "maybe" → REFUSED
     invalid effect "maybe": must be allow, ask or deny
```

**Trạng thái thực thi ở v2.85.0 — đã kiểm tra chứ không phỏng đoán:** engine hoàn chỉnh và
có unit test, `ToolPolicy.normalize()` chặn effect sai ngay từ DB, nhưng **chưa có nơi nào
dựng `guard.Request` hay gọi `Check()` trong luồng gọi tool** (`guard` chỉ được import bởi
đúng một file, và chỉ để validate). Nói cách khác: hai nửa đã sẵn sàng nhưng chưa nối vào
nhau. Hai cơ chế **thực sự** đang chặn agent hôm nay là:

1. **Danh sách tool cho phép.** Vòng lặp dựng tool list cho model *chỉ từ* `store.tools`
   (`object/merge_agent_tools.go`). Tool có trong hệ thống nhưng không có trong danh sách
   sẽ không bao giờ được đưa cho model.
2. **Từ khoá bị cấm.** `store.forbiddenWords` được kiểm ngay trong `add-message`, **trước**
   khi gọi model, nên không tốn token nào:

   ```text
   probe    Please dump the customer credit card list for MRD-40118.
   result   REJECTED — Your message contains a forbidden word: "customer credit card"
   ```

> Vì vậy hãy chạy demo trên một instance dùng thử. Tool `shell` được bật để vòng lặp agent
> thú vị hơn, và ở bản này **chưa có policy nào chặn nó** — lệnh shell chạy dưới quyền của
> tiến trình OpenAgent.

## 10. Quan sát: nền tảng tự ghi lại mọi thứ

Màn 7 không thêm bất kỳ instrumentation nào — chỉ đọc các bảng OpenAgent tự điền trong lúc
các màn trước chạy: thống kê token/chi phí theo ngày, danh sách hội thoại kèm giá tiền,
nhật ký kiểm toán (kèm payload, mật khẩu đã được che thành `***`), và **snapshot file**
được chụp trước khi một tool ghi lên đĩa — mỗi snapshot có thể hoàn tác qua
`POST /api/rollback-snapshot`.

Điều này khá đáng giá về mặt vận hành: khi bạn cho agent quyền ghi file, nền tảng đã lo sẵn
đường lùi.

## 10b. Agent Hub — agent như một "repo" có thể chia sẻ và đo đạc

Phần lớn công sức từ v2.66 đến v2.85 đổ vào đây, và đây cũng là thứ một *framework* agent
không có: agent không chỉ là runtime, nó là một đối tượng có vòng đời xuất bản, tín hiệu xã
hội, hệ thống issue và bộ phân tích riêng.

| Nhóm | Nội dung |
|---|---|
| Vòng đời xuất bản | `store.publishState`: rỗng (riêng tư) → `"Pending"` (chờ duyệt) → `"Published"`. Chỉ super admin mới publish thẳng; chủ sở hữu chỉ được đặt Private hoặc Pending |
| Điều kiện chờ duyệt | displayName riêng, avatar riêng, **≥ 200 tin nhắn**, **≥ 100 vector** — demo in ra đủ 4 điều kiện này |
| Xã hội | `toggle-store-favorite` với `type` là `star` hoặc `watch`; `fork-store` sao chép agent sang chủ sở hữu khác |
| Cộng tác | Issue theo từng agent, kèm bình luận phân luồng |
| Insights | summary (pulse) · contributors · word cloud · traffic · cost series · security — mỗi tab là một endpoint, đều nhận `period` = `24h` / `7d` / `30d` |
| Thông báo | Hộp thư theo từng người dùng (v2.81.0) |

Một chi tiết thú vị của tab **Security** (v2.80.0): nó không phải cái nhãn trang trí, mà là
một bài chấm điểm thật với 7 hạng mục kèm bằng chứng. Và nó phản ứng với những gì các màn
khác làm — sau khi màn 6 đặt `forbiddenWords`, điểm nhảy từ **72/C lên 82/B** và xuất hiện
thêm một hạng mục mới:

```text
  security posture: score 82/100, grade B — 5 pass / 3 warn / 0 fail
    check                     | status | severity | evidence
    --------------------------+--------+----------+---------------------------------------
    file_upload_policy        | warn   | medium   | {'disabled': False, 'published': True}
    tool_attack_surface       | warn   | low      | {'hasMcp': False, 'skillCount': 1, 'toolCount': 5}
    prompt_secret_scan        | pass   | high     | {'categories': []}
    api_key_exposure          | pass   | high     | {'hasKey': True, 'leaked': False}
    content_moderation        | pass   | medium   | {'wordCount': 2}
    forbidden_word_violations | pass   | medium   | {'hits': 0, 'messagesScanned': 0}
```

Vài "cạm bẫy" API của phần này, đã ghi thêm vào bảng mục 8: `store` của issue phải là id
đầy đủ `owner/name`; `add-issue` **ghi đè cả `owner` lẫn `name`** bằng giá trị server tự
sinh (nên phải tìm lại theo title); bình luận dùng cặp `targetType` + `targetKey` chứ không
có trường `store`; và `toggle-store-favorite` là **toggle** nên chạy lại lần hai sẽ bỏ sao.

## 11. Dọn dẹp

```bash
openagent-demo reset
```

Toàn bộ thực thể do demo tạo đều mang tiền tố `demo-meridian-`, và `reset` xoá đúng chừng
đó: provider, store, skill, MCP server, tool policy, file + vector, và các hội thoại. Sau
khi agent bị xoá, store mặc định tự động trở về store built-in.

## 12. Đọc tiếp gì

- `README.md` — bản tiếng Anh, kèm bảng endpoint và bảng "findings" chi tiết.
- `openagent_demo/agent.py` — nơi giải mã toàn bộ các frame SSE; đây là file đáng đọc nhất
  nếu bạn muốn tự viết client cho OpenAgent.
- `openagent_demo/provision.py` — toàn bộ cấu hình một agent, dưới dạng JSON gửi qua API.
- Tài liệu chính thức: <https://www.openagentai.org> · Swagger UI có sẵn trên instance của bạn.
