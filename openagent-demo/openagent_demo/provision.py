"""Act 0 — build the agent from nothing, over the REST API only.

In OpenAgent a **Store is the agent**: it binds a model provider, an embedding
provider, a knowledge base, a tool set, a skill set, an MCP server and a system
prompt into one addressable thing (the admin UI shows it under /agents/<owner>/<name>).
Everything below is what the admin UI would have you click through.
"""

from __future__ import annotations

import re
import secrets
from pathlib import Path

from . import mcp_server
from .client import OpenAgentClient, qualify
from .config import OWNER, PREFIX, Settings

# Built-in tools OpenAgent seeds on first boot; the agent gets the ones that need
# no extra credentials. (`web_browser`/`browser_use`/`gui`/`video_download` exist too —
# they need a real browser or Windows, so they are left out of the default set.)
AGENT_TOOLS = ["time", "web_search", "web_fetch", "shell", "office"]

PROMPT = """You are the Meridian Freight Ops Desk — the internal assistant for a mid-size
freight forwarder. You answer questions from dispatchers and duty managers.

Rules of the desk:
- Policy, SLA thresholds and incident codes come from the Meridian handbook in your
  knowledge base. Quote the handbook, and name the section you took it from.
- Live shipment state is never in the handbook. Use the Meridian MCP tools for it.
- Anything about the outside world (weather, port news, holidays) needs a web lookup.
- When you are asked to write an incident postmortem, load the meridian-postmortem
  skill first and follow its format exactly.
- Be terse. Dispatchers are reading you on a phone in a truck yard."""


def _slug_frontmatter(skill_md: str) -> tuple[str, str, str]:
    """Pull (name, description, body) out of a SKILL.md.

    OpenAgent's own loader parses the same YAML frontmatter (name / description /
    homepage / metadata); `add-skill` is a raw insert, so the client fills the columns.
    """
    match = re.match(r"^\s*---\s*\n(.*?)\n---\s*\n?(.*)$", skill_md, re.DOTALL)
    if not match:
        return "", "", skill_md
    header, body = match.group(1), match.group(2)
    fields = dict(
        (m.group(1), m.group(2).strip().strip('"'))
        for m in re.finditer(r"^(name|description):\s*(.+)$", header, re.MULTILINE)
    )
    return fields.get("name", ""), fields.get("description", ""), body


def provision(client: OpenAgentClient, settings: Settings, *, with_mcp: bool = True) -> dict:
    """Create/refresh every entity the demo needs. Idempotent — safe to re-run."""
    report: dict[str, str] = {}

    # 1. Model provider — the agent's brain. "OpenAI Compatible" routes to any
    #    /v1/chat/completions endpoint: NVIDIA, vLLM, Ollama, OpenAI itself.
    #    subType carries the model id; providerUrl the base url; clientSecret the key.
    report["model provider"] = client.upsert(
        "provider",
        {
            "owner": OWNER,
            "name": settings.model_provider,
            "displayName": f"Meridian brain ({settings.llm_model})",
            "category": "Model",
            "type": "OpenAI Compatible",
            "subType": settings.llm_model,
            "providerUrl": settings.llm_base_url,
            "clientSecret": settings.llm_api_key,
            "temperature": 0.2,
            "topP": 0.9,
            # Prices are what makes the usage/cost dashboards non-empty.
            "inputPricePerThousandTokens": settings.llm_input_price,
            "outputPricePerThousandTokens": settings.llm_output_price,
            "currency": settings.currency,
            "state": "Active",
        },
    )

    # 2. Embedding provider — turns handbook chunks into vectors for retrieval.
    report["embedding provider"] = client.upsert(
        "provider",
        {
            "owner": OWNER,
            "name": settings.embedding_provider,
            "displayName": f"Meridian embeddings ({settings.embedding_model})",
            "category": "Embedding",
            "type": "Ollama",
            "subType": settings.embedding_model,
            "providerUrl": settings.embedding_base_url,
            "clientSecret": settings.embedding_api_key,
            "inputPricePerThousandTokens": settings.embedding_price,
            "currency": settings.currency,
            "state": "Active",
        },
    )

    # 3. Skill — a Claude-Code-style SKILL.md. Only its *description* is injected
    #    into the prompt; the body is pulled on demand by the `load_skill` builtin.
    skill_path = settings.examples_dir / "skills" / "meridian-postmortem" / "SKILL.md"
    if skill_path.is_file():
        raw = skill_path.read_text(encoding="utf-8")
        _, description, body = _slug_frontmatter(raw)
        report["skill"] = client.upsert(
            "skill",
            {
                "owner": OWNER,
                "name": settings.skill,
                "displayName": "Meridian incident postmortem",
                "type": "Ops",
                "description": description,
                "emoji": "🚚",
                "skillMd": raw,
                "content": body,
                "references": [],
                "state": "Active",
            },
        )
    else:
        report["skill"] = f"skipped (missing {skill_path})"

    # 4. MCP server — Meridian's private shipment data. OpenAgent connects over
    #    StreamableHTTP and syncs the tool list into the Server row.
    if with_mcp:
        report["mcp server"] = client.upsert(
            "server",
            {
                "owner": OWNER,
                "name": settings.mcp_server,
                "displayName": "Meridian shipment MCP",
                "url": settings.mcp_url,
                "token": "",
                "tools": [],
                # test-mcp-server invokes this exact call, so a probe is a real round trip.
                "testContent": mcp_server.TEST_CALL,
                "isDefault": False,
            },
        )

    # 5. Tool policies — rules for the tool permission guard added in v2.84.0/v2.85.0:
    #    allow / ask / deny matched on (subject, tool, category, resource), highest
    #    priority wins. Effects are validated against guard.Effect at write time. As of
    #    v2.85.0 nothing calls guard.Check on the tool-call path yet — see `guardrails`.
    for policy in _policies(settings):
        client.upsert("tool-policy", policy)
    report["tool policies"] = f"{len(_policies(settings))} rules (declared)"

    # 6. The agent itself. Reuse the existing externalApiKey if the store already
    #    exists, so the OpenAI-compatible act keeps working across re-provisions.
    existing = client.get("get-store", id=qualify(settings.agent)) or {}
    api_key = existing.get("externalApiKey") or f"oa-{secrets.token_hex(16)}"
    report["agent"] = client.upsert(
        "store",
        {
            "owner": OWNER,
            "name": settings.agent,
            "displayName": "Meridian Ops Desk",
            "title": "Meridian Ops Desk",
            # Files land in the built-in local-filesystem storage provider seeded on boot.
            "storageProvider": "provider-storage-built-in",
            "storageSubpath": "",
            "splitProvider": "Default",  # .md files are split by Markdown headings regardless
            "searchProvider": "Default",  # cosine similarity over the store's vectors
            "modelProvider": settings.model_provider,
            "embeddingProvider": settings.embedding_provider,
            # Left empty on purpose: a store pointing at an unreachable MCP server fails
            # every turn. The `mcp` act attaches it once test-mcp-server succeeds.
            "mcpServer": "",
            "skills": [settings.skill],
            "tools": AGENT_TOOLS,
            "knowledgeCount": settings.knowledge_count,
            "memoryLimit": 10,  # conversation turns kept in context
            "frequency": 10000,
            "limitMinutes": 15,
            "prompt": PROMPT,
            "welcome": "Meridian Ops Desk online.",
            "welcomeTitle": "Meridian Ops Desk",
            "welcomeText": "Ask about policy, live shipments, or write a postmortem.",
            "suggestionCount": 0,  # off: keeps the streamed answer free of carrier blocks
            "exampleQuestions": [],
            "vectorStores": [],
            "childStores": [],
            "childModelProviders": [],
            "forbiddenWords": [],
            "owners": [],
            "propertiesMap": {},
            # Turns the agent into a drop-in OpenAI endpoint (see act 5).
            "externalApiKey": api_key,
            # Required for retrieval to engage, not cosmetic: at query time the loop calls
            # GetEmbeddingProviderFromContext(owner, "") which resolves the *default store's*
            # embedding provider, not the chat's store's. Without this the turn reports
            # "No embedding model configured" and answers with no knowledge base.
            # GetDefaultStore returns the first store with isDefault, so this wins without
            # touching store-built-in. (update-store refuses to *unset* a default — "there
            # must be one default store" — so `reset` deletes the agent instead, after which
            # GetDefaultStore falls back to the newest Active store, i.e. the built-in one.)
            "isDefault": True,
            "state": "Active",
        },
    )
    (settings.state_dir / "api-key").write_text(api_key, encoding="utf-8")
    report["api key"] = f"{api_key[:11]}… (saved to {settings.state_dir / 'api-key'})"
    return report


def _policies(settings: Settings) -> list[dict]:
    """Least-privilege rules for the desk, in the guard engine's own model: effect is
    allow | ask | deny, higher priority wins (deny > ask > allow on a tie), Subject carries
    role hierarchy, Category is a capability class, Tool/Resource accept globs, and "" or
    "*" means any. Stored and validated by the API; see guardrails.py on enforcement."""
    return [
        # Broadest rule, lowest priority: reading anything is fine. Written against the
        # *category* rather than a tool list, so new read-only tools inherit it.
        {
            "owner": OWNER,
            "name": f"{PREFIX}-policy-allow-read",
            "displayName": "Allow read-class tools",
            "store": settings.agent,
            "subject": "*",
            "tool": "*",
            "category": "read",
            "resource": "*",
            "effect": "allow",
            "priority": 10,
            "state": "Active",
        },
        # Everything else the desk can do is allowed too, but a notch above so it is
        # explicit rather than falling through to the engine default.
        {
            "owner": OWNER,
            "name": f"{PREFIX}-policy-allow-baseline",
            "displayName": "Allow the desk's remaining tools",
            "store": settings.agent,
            "subject": "*",
            "tool": "*",
            "category": "*",
            "resource": "*",
            "effect": "allow",
            "priority": 20,
            "state": "Active",
        },
        # Anything that executes gets a human in the loop (an "ask" is resolved by the
        # host's Approver, not by the engine).
        {
            "owner": OWNER,
            "name": f"{PREFIX}-policy-ask-exec",
            "displayName": "Confirm before anything executes",
            "store": settings.agent,
            "subject": "*",
            "tool": "*",
            "category": "exec",
            "resource": "*",
            "effect": "ask",
            "priority": 50,
            "state": "Active",
        },
        # Highest priority, and a deny: no approval prompt can talk you into this one.
        {
            "owner": OWNER,
            "name": f"{PREFIX}-policy-deny-destructive",
            "displayName": "Never delete recursively from the shell",
            "store": settings.agent,
            "subject": "*",
            "tool": "shell",
            "category": "exec",
            "resource": "*rm *",
            "effect": "deny",
            "priority": 100,
            "state": "Active",
        },
    ]


def teardown(client: OpenAgentClient, settings: Settings) -> list[str]:
    """Delete everything this demo created (prefix-scoped — nothing else is touched)."""
    removed = []
    # Prefix-scoped rather than name-list-scoped, so renaming a rule between versions of
    # the demo cannot leave an orphan behind.
    stored = client.get("get-tool-policies", owner=OWNER) or []
    for name in sorted({p["name"] for p in stored if str(p.get("name", "")).startswith(f"{PREFIX}-policy")}):
        if client.delete("tool-policy", name):
            removed.append(f"tool-policy/{name}")
    for entity, name in [
        ("store", settings.agent),
        ("server", settings.mcp_server),
        ("skill", settings.skill),
        ("provider", settings.model_provider),
        ("provider", settings.embedding_provider),
    ]:
        if client.delete(entity, name):
            removed.append(f"{entity}/{name}")
    # Files, their vectors and the demo's chats all hang off the store.
    for file in client.get("get-global-files") or []:
        if file.get("store") == settings.agent:
            try:
                client.post("delete-file", file)  # needs the full row (storage key + provider)
                removed.append(f"file/{file['name']}")
            except Exception:  # noqa: BLE001 — teardown is best-effort
                pass
    for vector in client.get("get-vectors", store=settings.agent) or []:
        client.delete("vector", vector["name"])
    for chat in client.get("get-global-chats") or []:
        if chat.get("store") == settings.agent:
            client.delete("chat", chat["name"])
    key_file = Path(settings.state_dir) / "api-key"
    key_file.unlink(missing_ok=True)
    return removed
