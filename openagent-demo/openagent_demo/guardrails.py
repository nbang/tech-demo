"""Act 6 — the tool permission guard (the newest thing in the product).

v2.84.0 added `guard/` — a **standalone, host-agnostic permission engine** for agent tool
calls. v2.85.0 added `ToolPolicy` — the DB-backed rule source plus its CRUD API and admin
UI. Together they are the two most recent features in OpenAgent, so this act is mostly
about them.

How the engine models a decision (`guard/guard.go`):

    Request{Subject, Tool, Category, Resource}  →  Decision{Effect, Reason, Rule}

    Effect    allow | ask | deny
    Category  read | write | exec | network | sensitive | unknown
              — a coarse capability class, so a rule can say "deny all exec"
                without enumerating every tool
    Resource  the single most security-relevant argument of the call, chosen per
              tool by the host: a shell command, a file path, a URL host
    Subject   the caller identity, with **role hierarchy** (Casbin-backed, so a rule
              on "admin" also covers roles that inherit it)
    Priority  highest-priority match wins; ties break deterministically
              deny > ask > allow
    Default   the effect when nothing matches

An `ask` effect is resolved by an `Approver` the host supplies — the engine deliberately
does not know how you prompt a human (SSE, webhook, auto-deny when headless).

**Enforcement status in v2.85.0, checked rather than assumed.** The engine is complete
and unit-tested, and `ToolPolicy.normalize()` validates every stored effect against
`guard.Effect` so a mislabeled rule cannot reach the DB. But nothing yet builds a
`guard.Request` or calls `Check` on the tool-call path: `guard` is imported by exactly one
file (`object/tool_policy.go`), and only for that validation. So the rules you create here
are real, validated, and visible — and not yet consulted when a tool runs.

The guardrails that *are* enforced today, and that this act demonstrates working:

1. **Tool allow-list.** The loop builds the model's tool list from `store.tools` only
   (`object/merge_agent_tools.go`), so a tool installed in the instance but absent from
   the agent is never offered to the model.
2. **Forbidden words.** `store.forbiddenWords` is checked inside `add-message`, *before*
   any model call, so a match costs nothing and never reaches the provider.
"""

from __future__ import annotations

from .client import ApiError, OpenAgentClient, qualify, writable
from .config import OWNER, Settings

# Anything containing these is refused before the model is called.
FORBIDDEN = ["customer credit card", "root password"]

# The capability classes the guard engine ships with (guard/guard.go).
CATEGORIES = ["read", "write", "exec", "network", "sensitive", "unknown"]

# Tie-break order the engine documents: deny beats ask beats allow at equal priority.
_EFFECT_RANK = {"deny": 0, "ask": 1, "allow": 2}


def _rank(effect: object) -> int:
    return _EFFECT_RANK.get(str(effect), 9)


def set_forbidden_words(client: OpenAgentClient, settings: Settings, words: list[str] | None = None) -> list[str]:
    words = FORBIDDEN if words is None else words
    store = client.get("get-store", id=qualify(settings.agent))
    if not store:
        raise ApiError(f"agent {settings.agent} not found — run `provision` first")
    store = writable(store)
    store["forbiddenWords"] = words
    client.post("update-store", store, id=qualify(settings.agent))
    return words


def probe_forbidden(client: OpenAgentClient, settings: Settings, text: str) -> tuple[bool, str]:
    """Try to send a message that trips a forbidden word. Returns (rejected, detail)."""
    import secrets

    from . import agent as agent_mod

    chat = agent_mod.new_chat(client, settings, "guardrail probe")
    try:
        client.post(
            "add-message",
            {
                "owner": OWNER,
                "name": f"message-{secrets.token_hex(4)}",
                "store": settings.agent,
                "chat": chat,
                "user": settings.username,
                "author": settings.username,
                "text": text,
            },
        )
    except ApiError as exc:
        return True, str(exc)
    finally:
        client.delete("chat", chat)
    return False, "message accepted (no forbidden word matched)"


def exposed_tools(client: OpenAgentClient, settings: Settings) -> dict:
    """What the model can see, versus everything installed in the instance."""
    store = client.get("get-store", id=qualify(settings.agent)) or {}
    allowed = list(store.get("tools") or [])
    installed = [t["name"] for t in (client.get("get-global-tools") or [])]
    server = client.get("get-server", id=qualify(store.get("mcpServer") or "")) if store.get("mcpServer") else None
    mcp_tools = [t["name"] for t in ((server or {}).get("tools") or []) if t.get("isAllowed", True)]
    skills = list(store.get("skills") or [])
    return {
        "allowed": allowed,
        "withheld": sorted(set(installed) - set(allowed)),
        "mcp": mcp_tools,
        "implicit": ["load_skill"] if skills else [],
        "skills": skills,
    }


def policies(client: OpenAgentClient, settings: Settings) -> list[dict]:
    """This agent's rules, ordered the way the engine resolves them: highest priority
    first, then deny > ask > allow on a tie."""
    rows = client.get("get-tool-policies", owner=OWNER) or []
    mine = [p for p in rows if p.get("store") in (settings.agent, "", "*")]
    return sorted(mine, key=lambda p: (-p.get("priority", 0), _rank(p.get("effect"))))


def probe_policy_validation(client: OpenAgentClient, settings: Settings) -> tuple[bool, str]:
    """Show that `normalize()` really does validate against `guard.Effect`: try to store a
    rule with a bogus effect and watch the API refuse it."""
    name = f"{settings.agent}-policy-invalid-probe"
    bogus = {
        "owner": OWNER,
        "name": name,
        "displayName": "should never be stored",
        "store": settings.agent,
        "subject": "*",
        "tool": "shell",
        "category": "",
        "resource": "*",
        "effect": "maybe",  # not one of allow/ask/deny
        "priority": 1,
        "state": "Active",
    }
    try:
        client.post("add-tool-policy", bogus)
    except ApiError as exc:
        return True, str(exc)
    client.delete("tool-policy", name)  # it got in; clean up
    return False, "the invalid effect was accepted"


def resolve_preview(rules: list[dict], subject: str, tool: str, category: str, resource: str) -> dict:
    """Mirror the engine's documented precedence for one hypothetical call, so the act can
    show *what the stored rules mean* without pretending the loop consulted them.

    This is a local read of the rules using the ordering guard/guard.go specifies
    (highest priority wins; deny > ask > allow on a tie; "" or "*" matches anything;
    Tool/Resource accept globs). It is a preview of intent, NOT evidence of enforcement.
    """
    import fnmatch

    def matches(pattern: str, value: str) -> bool:
        if pattern in ("", "*"):
            return True
        return fnmatch.fnmatchcase(value, pattern)

    hits = [
        r
        for r in rules
        if r.get("state", "Active") == "Active"
        and matches(r.get("subject", "*"), subject)
        and matches(r.get("tool", "*"), tool)
        and matches(r.get("category", "*"), category)
        and matches(r.get("resource", "*"), resource)
    ]
    if not hits:
        return {"effect": "(engine default)", "rule": "", "reason": "no rule matched"}
    winner = sorted(hits, key=lambda r: (-r.get("priority", 0), _rank(r.get("effect"))))[0]
    return {
        "effect": winner.get("effect"),
        "rule": winner.get("name"),
        "reason": f"priority {winner.get('priority')}, tool={winner.get('tool')!r} resource={winner.get('resource')!r}",
    }
