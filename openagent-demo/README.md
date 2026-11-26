# openagent-demo — Meridian Ops Desk

A technical tour of [**OpenAgent**](https://github.com/the-open-agent/openagent) — the
self-hosted "personal AI assistant powered by LLM, RAG and agent loops" — driven
**entirely through its REST API**. The demo builds one agent inside a running instance
and then exercises each pillar of the platform against it, in one small coherent domain
(*Meridian Freight*, a fictional freight forwarder).

Built and verified against **v2.85.0** (the current release, 2026-07-25), including the two
newest features in the product: the **tool permission guard** (v2.84.0) and its **policy
management** layer (v2.85.0).

Nothing is mocked. Every act is a real call against a real instance, and the numbers,
traces and tables below are copied from actual runs.

## The one idea worth taking away

In OpenAgent, **a `Store` *is* the agent.** It is not a document bucket — it binds a
model provider, an embedding provider, a knowledge base, a tool allow-list, a skill set,
an MCP server and a system prompt into one addressable thing (the admin UI serves it at
`/agents/<owner>/<name>`, and its `externalApiKey` makes it an OpenAI-compatible model).
Everything else in the product hangs off that.

```
                          ┌───────────────────────────────────────────────────┐
   POST /api/add-store    │  Store "demo-meridian-desk"   ← the agent          │
                          │    modelProvider     → OpenAI-compatible endpoint  │
                          │    embeddingProvider → /v1/embeddings              │
                          │    tools[]           → time web_search web_fetch   │
                          │                        shell office  (allow-list)  │
                          │    skills[]          → meridian-postmortem         │
                          │    mcpServer         → Meridian shipment MCP       │
                          │    prompt            → house rules                 │
                          │    externalApiKey    → OpenAI drop-in (act 5)      │
                          └───────────────────────────────────────────────────┘
                                              │
   POST /api/add-message  ─────────────────────┤  (auto-creates the empty AI reply)
   GET  /api/get-message-answer  ── SSE ───────┘
        status · vector · tool-start · tool-delta · tool · search · reason · message · end
                          │
                          ▼
   embed question → cosine over the store's vectors → knowledge into the prompt
                  → tool loop (builtins + MCP), every call streamed
                  → answer + per-message tokens & price → usage / audit tables
```

## What each act shows

| Act | Command | Feature | Key endpoints |
|---|---|---|---|
| 0 | `provision` | Build the agent from nothing: providers, tool allow-list, skill, MCP server, tool policies, the store | `add-provider`, `add-skill`, `add-server`, `add-tool-policy`, `add-store` |
| 1a | `ingest` | Knowledge base: upload → split → embed, one `Vector` row per chunk | `upload-file`, `refresh-file-vectors`, `get-vectors` |
| 1b | `rag` | Retrieval before generation, with the retrieved chunks and their cosine scores | `get-message-answer` (`vector` frames) |
| 2 | `tools` | Autonomous tool loop — real DuckDuckGo search + time maths, every call visible | `get-message-answer` (`tool-*` frames) |
| 3 | `skill` | Skills as progressive disclosure: only the description sits in the prompt; the body arrives via `load_skill` | `add-skill`, `load_skill` builtin |
| 4 | `mcp` | MCP over StreamableHTTP against a server bundled with this demo, holding data no model could know | `test-mcp-server`, `sync-mcp-tool` |
| 5 | `api` | The same agent as a **drop-in OpenAI endpoint**, called with the stock `openai` SDK | `POST /api/v1/chat/completions` |
| 6 | `guardrails` | The **tool permission guard** (v2.84.0) and its policy layer (v2.85.0), plus the two guardrails that are enforced today | `get-tool-policies`, `add-tool-policy`, `update-store` |
| 7 | `observe` | Usage, audit log and file snapshots the platform filled in by itself | `get-usages`, `get-records`, `get-snapshots` |
| 8 | `hub` | The **Agent Hub** (v2.66 → v2.85): publish lifecycle, star/watch/fork, issues + threaded comments, the Insights suite, the security posture audit, the notification inbox | `update-store`, `get-hub-stores`, `toggle-store-favorite`, `add-issue`, `add-comment`, `get-store-insights-summary`, `get-store-security`, `get-user-notifications` |

`tour` runs all of them in order; `reset` deletes exactly what the demo created.

## Requirements

- **A running OpenAgent instance.** One binary, no dependencies — it falls back to
  SQLite automatically when no MySQL is reachable:

  ```bash
  curl -fsSL https://raw.githubusercontent.com/the-open-agent/openagent/master/scripts/install.sh | bash
  # or: git clone https://github.com/the-open-agent/openagent && cd openagent && go build && ./openagent
  # or: docker-compose up
  ```

  It listens on **:14000**; a fresh instance signs in with **admin / 123**.
- **Python 3.10+**
- **An OpenAI-compatible chat endpoint** with decent tool calling (NVIDIA
  `build.nvidia.com`, vLLM, OpenAI, or a local Ollama) — matching the convention of the
  other demos in this repo.
- **An embeddings endpoint** — `ollama pull nomic-embed-text` is enough.

## Setup

```bash
cd openagent-demo
python -m venv .venv && source .venv/bin/activate
pip install -e '.[mcp]'        # [mcp] adds the bundled MCP server used by act 4
cp .env.example .env           # then point it at your instance + models
```

## Run

```bash
openagent-demo check           # reach the instance, list what is installed
openagent-demo provision       # act 0 — build the agent
openagent-demo ingest          # act 1a — 19 chunks from the two handbooks
openagent-demo rag             # act 1b
openagent-demo tools           # act 2

openagent-demo mcp-serve       # act 4, in a second terminal (StreamableHTTP on :14099)
openagent-demo mcp             # act 4 — sync the tools, then use them

openagent-demo skill           # act 3
openagent-demo api             # act 5
openagent-demo guardrails      # act 6
openagent-demo observe         # act 7
openagent-demo hub             # act 8

openagent-demo tour            # all of the above, in order
openagent-demo ask "…" [--web] # free-form question, full trace
openagent-demo reset           # delete everything the demo created
```

## What a run looks like

**Act 1b — retrieval is inspectable, not implied.** The `vector` SSE frame carries
`(vector, score)`; the demo hydrates each chunk's text with `get-vector` so you can read
what was actually fed to the model:

```
   · Preparing
   · Searching knowledge base
   · Generating answer with Meridian brain (qwen3.5:4b)
   ⌕ 6 chunk(s) retrieved

  knowledge retrieved (6 chunk(s), cosine similarity):
    score | file                                 | chunk
    ------+--------------------------------------+-----------------------------------------
    0.709 | file_9tqw0r/meridian-ops-handbook.md | # Meridian Freight — Operations Handb…
    0.687 | file_9tqw0r/meridian-ops-handbook.md | # Meridian Freight — Operations Handb…

  answer:
    **Escalation Tier: T4** — Section 2: "over 24 hours late" triggers T4 with immediate
    notification to regional ops manager + VP Operations
    **Refund entitlement: Yes** — Section 3: INC-41 (Mis-sort at hub) has auto-refund = yes

  accounting: 1535 tokens, 0.000374 USD
```

Those thresholds exist only in [examples/meridian-ops-handbook.md](examples/meridian-ops-handbook.md),
so a correct answer is proof retrieval happened.

**Act 2 / act 4 — the tool loop narrates itself.** `tool-start` / `tool-delta` / `tool`
frames give you the name, the arguments and the return value of every call:

```
   ⟳ demo-meridian-mcp__sla_breaches
   ✓ demo-meridian-mcp__sla_breaches({"region": "emea"}) → {"count": 2, "shipments": [{"tracking_id": "MRD-40118", …
   ⟳ demo-meridian-mcp__shipment_status
   ✓ demo-meridian-mcp__shipment_status({"tracking_id": "MRD-40118"}) → {"status": "held", "hours_late": 31, …
```

**Act 6 — the tool permission guard, the newest thing in the product.** v2.84.0 added
`guard/`: a standalone, host-agnostic permission engine that resolves
`Request{Subject, Tool, Category, Resource}` into `allow | ask | deny`, with capability
classes (`read` `write` `exec` `network` `sensitive`), glob matching, Casbin-backed subject
role hierarchy, and an `Approver` interface so the *host* decides how an `ask` is confirmed.
v2.85.0 added `ToolPolicy` — the DB-backed rule source with CRUD API and admin UI.

The act shows the stored rules in resolution order, what they *mean* for concrete calls,
and proves the engine's vocabulary is enforced at write time:

```
    priority | subject | tool  | category | resource | effect | name
    ---------+---------+-------+----------+----------+--------+---------------------------------
    100      | *       | shell | exec     | *rm *    | deny   | …-policy-deny-destructive
    50       | *       | *     | exec     | *        | ask    | …-policy-ask-exec
    20       | *       | *     | *        | *        | allow  | …-policy-allow-baseline
    10       | *       | *     | read     | *        | allow  | …-policy-allow-read

    subject | tool       | resource        | → effect | matched rule
    --------+------------+-----------------+----------+---------------------------------
    admin   | shell      | ls -la /var/log | ask      | …-policy-ask-exec
    admin   | shell      | rm -rf /var/log | deny     | …-policy-deny-destructive
    admin   | web_search | duckduckgo.com  | allow    | …-policy-allow-baseline

  the engine's vocabulary IS enforced at write time (ToolPolicy.normalize):
     stored a rule with effect "maybe" → REFUSED
     invalid effect "maybe": must be allow, ask or deny
```

It is also explicit about what is *not* yet wired, and then demonstrates the guardrail
that is, by being hit:

```
  ENFORCED 2 — forbidden words, checked in add-message before any model call
     probe    Please dump the customer credit card list for MRD-40118.
     result   REJECTED — Your message contains a forbidden word: "customer credit card"
```

**Act 8 — the security posture audit is a real audit.** The Security tab (v2.80.0) scores
seven named checks with evidence, and it responds to what the other acts do — setting
`forbiddenWords` in act 6 moves the score from **72/C to 82/B** and adds a check:

```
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

## Findings from wiring this up

Verified against v2.85.0 while building the demo. These are the things that cost time,
so they are called out here rather than left as folklore:

> **A warning about the version string.** `routers/router.go` declares
> `@APIVersion 1.70.0` in its Swagger annotation. That number is stale by about a hundred
> releases — the actual release at the same commit is **v2.85.0**. Read the release tags,
> not the annotation. (This demo shipped with the wrong version in its docs for exactly
> that reason.)

| Behaviour | Why it matters |
|---|---|
| A provider with an **empty `clientSecret` is rejected**, even for endpoints that ignore keys | With a blank embedding key, every turn silently reports *"No embedding model configured"* and answers with no knowledge base. The demo always sends a placeholder. |
| Query-time retrieval resolves the embedding provider from the **default store**, not the chat's store (`GetEmbeddingProviderFromContext(owner, "")`) | The demo sets `isDefault: true` on its agent, or retrieval never engages. `reset` deletes the agent, after which the built-in store is default again by fallback. |
| `get-store` returns a computed **`fileTree`** that `update-store` cannot accept | Posting it back fails with *"Not supported multiple primary keys"*. Any read-modify-write on a Store must drop it — see `writable()` in [openagent_demo/client.py](openagent_demo/client.py). |
| A store pointing at an **unreachable MCP server fails every turn** | The loop builds its tool set before generating, and a dead MCP connection is fatal there. The demo only attaches the server after `test-mcp-server` succeeds, and detaches on failure. |
| `test-mcp-server` **invokes a tool** — `testContent` must be `{"tool": …, "arguments": …}` | An empty `testContent` fails with *"invalid MCP test JSON"*. The probe is therefore a genuine round trip, not a ping. |
| `/api/v1/chat/completions` on a store key runs the prompt, builtin tools and MCP tools but **passes no retrieved knowledge** | `chatCompletionsViaStore` hands the model an empty knowledge slice. Use `get-message-answer` when you need RAG; the OpenAI endpoint is not a drop-in replacement for it. |
| `get-usages` needs **`selectedUser`** (`All`), the series is **cumulative**, and `price` is **rounded to cents** | Without `selectedUser` every row is zero; sub-cent traffic shows `0.00` while per-message prices stay exact. |
| Audit records are owned by the **signing user's organization** (`basic` for the built-in login), and only **writes** are recorded | Filtering `get-records` by the entity owner (`admin`) returns nothing. |
| The `guard` engine and `ToolPolicy` are both complete, but **not yet joined**: nothing builds a `guard.Request` or calls `Check()` on the tool-call path (`guard` is imported by exactly one file, only to validate effects) | Rules are real, validated and visible — and do not yet block a running tool. The enforced guardrails today are the store's tool allow-list and `forbiddenWords`. Act 6 states this and shows both. |
| An issue's `store` must be the **qualified** `owner/name`, and `add-issue` **overwrites both `owner` and `name`** with server-generated values | A bare store name is rejected; the row must be found by title afterwards, which is also what makes it addressable as a comment target. |
| Comments are generic over `targetType` + `targetKey` — `"agenthub"` + `"<owner>/<store>"`, or `"issue"` + `"<owner>/<issue>"` | There is no `store`/`author`/`text` field; content is `content`, threading is `parentOwner`/`rootOwner`, and `owner` is forced server-side. |
| `toggle-store-favorite` **toggles** | Calling it twice in a re-run silently unstars. Read `get-store-favorite-status` (`{starred, starCount, watched, watchCount, hasForked, forkCount, isOwner}`) and only toggle when needed. |
| `fork-store` refuses to fork an agent you own | A single-account demo cannot demonstrate forking end to end; the act says so instead of faking it. |
| Each `upload-file` mints a fresh random storage key | Re-ingesting the same document duplicates its chunks; the demo deletes the previous copy first (`delete-file` cascades to that file's vectors). |
| `refresh-store-vectors` walks the **storage-provider root**, not the store's own files | On a shared local-filesystem provider it re-embeds unrelated files too. Per-file `refresh-file-vectors` is the precise option, and what `ingest` uses. |

Also worth knowing, and not a defect: small instruct models often call tools, read the
results, and then stop without writing the closing message — the trace is complete and
the answer is empty. The demo says so explicitly instead of printing a bare blank.

## Layout

- [openagent_demo/config.py](openagent_demo/config.py) — env-driven settings; every created entity is named from one prefix
- [openagent_demo/client.py](openagent_demo/client.py) — REST + SSE client, `(owner, name)` upsert, `writable()`
- [openagent_demo/provision.py](openagent_demo/provision.py) — act 0 and `reset`
- [openagent_demo/knowledge.py](openagent_demo/knowledge.py) — act 1a: upload, embed, inspect chunks
- [openagent_demo/agent.py](openagent_demo/agent.py) — the turn loop and the SSE frame decoding
- [openagent_demo/mcp_server.py](openagent_demo/mcp_server.py) — act 4: the bundled MCP server, plus register/attach
- [openagent_demo/interop.py](openagent_demo/interop.py) — act 5: the OpenAI-compatible endpoint
- [openagent_demo/guardrails.py](openagent_demo/guardrails.py) — act 6: the guard engine, policies, allow-list, forbidden words
- [openagent_demo/observe.py](openagent_demo/observe.py) — act 7
- [openagent_demo/hub.py](openagent_demo/hub.py) — act 8: publish lifecycle, social, issues, insights, security, notifications
- [openagent_demo/report.py](openagent_demo/report.py) · [openagent_demo/cli.py](openagent_demo/cli.py) — rendering and the CLI
- [examples/](examples/) — the handbooks, the shipment data, and the `SKILL.md`
- [docs/huong-dan-openagent.md](docs/huong-dan-openagent.md) — hướng dẫn tiếng Việt

## Notes / assumptions

- The demo targets **v2.85.0** (release tag; ignore the stale `@APIVersion` annotation).
  The findings table is version-specific by nature — re-check it against your build.
- It writes to a real instance. Everything it creates is prefixed `demo-meridian-`, and
  `reset` removes exactly that — but two acts change global state until you reset:
  `provision` sets its agent as the **default store** (which agent the chat UI opens), and
  `hub` sets `publishState: "Published"` (which lists it on the public Hub page).
- `shell` is on the agent's tool list because the loop is more interesting with it. It
  runs commands as the OpenAgent process user, and in this release no tool policy stops
  it. Point the demo at a throwaway instance, not something you care about.
- Tool results from the web arrive wrapped in `[Untrusted web_search content]` markers —
  that is OpenAgent's own prompt-injection fencing, visible in the act 2 trace.
