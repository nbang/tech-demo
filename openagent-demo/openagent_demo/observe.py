"""Act 7 — what the platform recorded while the agent worked.

Nothing here is instrumentation the demo added; these are OpenAgent's own tables,
filled as a side effect of the previous acts:

    get-usages?days=N&store=…      per-day users / chats / messages / tokens / price
    get-usage-heatmap?owner=…      message activity calendar
    get-records                    audit log — every write, with payload and response
    get-snapshots                  file-mutation snapshots taken before a tool wrote to disk
    get-chats / get-messages       the transcript, with per-message tokens and price

The per-agent analytics suite (pulse, contributors, word cloud, traffic, cost, security)
lives in the Agent Hub act instead — see hub.py.
"""

from __future__ import annotations

from .client import OpenAgentClient
from .config import OWNER, Settings


def usage(client: OpenAgentClient, settings: Settings, days: int = 7) -> list[dict]:
    """Per-day rollup for this agent.

    Two things to know about this endpoint, both easy to misread as bugs:
    - `selectedUser` is required. Omit it and every row comes back zero, because the
      filter is `message.User == user || user == "All"` and the default is "".
    - the series is **cumulative** — each day inherits the previous day's totals — and
      `price` is rounded to cents (`RefinePrice`), so sub-cent demo traffic reads 0.00
      even though the per-message prices are exact.
    """
    return client.get("get-usages", days=days, store=settings.agent, selectedUser="All") or []


def audit(client: OpenAgentClient, settings: Settings, limit: int = 15) -> tuple[list[dict], int]:
    """Most recent audit records, and the total count.

    Records are owned by the *signing user's organization* — "basic" for the built-in
    login, not "admin" — so filtering by the entity owner returns nothing. Only writes
    are recorded: `prepareRecord` drops every GET, and every *-record(s) call.
    """
    rows, count = client.get2(
        "get-records",
        owner=client.account_owner,
        p=1,
        pageSize=limit,
        sortField="id",
        sortOrder="descend",
    )
    return rows or [], int(count or 0)


def snapshots(client: OpenAgentClient, settings: Settings, limit: int = 10) -> list[dict]:
    """Snapshots captured before a tool modified a file — each one is rollback-able
    via POST /api/rollback-snapshot. Only file-writing tools produce them, so this is
    empty unless the agent has actually written something to disk."""
    rows, _ = client.get2(
        "get-snapshots",
        owner=client.account_owner,
        p=1,
        pageSize=limit,
        sortField="createdTime",
        sortOrder="descend",
    )
    return rows or []


def transcript(client: OpenAgentClient, settings: Settings) -> list[dict]:
    """Chats belonging to this agent, newest first, with token and price totals."""
    chats = [c for c in (client.get("get-global-chats") or []) if c.get("store") == settings.agent]
    return sorted(chats, key=lambda c: c.get("createdTime", ""), reverse=True)


def messages(client: OpenAgentClient, chat: str) -> list[dict]:
    return client.get("get-messages", chat=chat) or []


def system(client: OpenAgentClient) -> dict:
    """Instance facts: version, and the counters the admin dashboard shows."""
    info = {}
    try:
        info["version"] = client.get("get-version-info") or {}
    except Exception:  # noqa: BLE001
        info["version"] = {}
    try:
        info["system"] = client.get("get-system-info") or {}
    except Exception:  # noqa: BLE001
        info["system"] = {}
    return info
