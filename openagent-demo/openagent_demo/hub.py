"""Act 8 — the Agent Hub: agents as shareable, reviewable, measurable objects.

This is what most of v2.66 → v2.85 went into, and it is the part of OpenAgent that has no
equivalent in an agent *framework*: an agent is not just a runtime, it is an object with a
publish lifecycle, social signals, an issue tracker and an analytics suite.

    publish lifecycle   store.publishState: "" (private) → "Pending" (review) → "Published"
                        Only the super admin publishes directly; an owner may only set
                        Private or Pending, and Pending has hard eligibility gates
                        (custom display name, custom avatar, >=200 messages, >=100 vectors).
    social              toggle-store-favorite with type "star" or "watch";
                        fork-store copies an agent to another owner
    collaboration       issues per agent, with threaded comments
    insights            summary (pulse) · contributors · word cloud · traffic ·
                        cost series · security — each scoped to a period (24h | 7d | 30d)
    notifications       a per-user inbox fed by hub events

Everything here is read or written through the same REST surface as the rest of the demo.
"""

from __future__ import annotations

import secrets

from .client import ApiError, OpenAgentClient, qualify, writable
from .config import OWNER, Settings

PERIOD = "7d"

# The gates an agent must pass before it may even be submitted for review
# (object/store_count.go). Surfaced because failing them is the normal case.
REVIEW_GATES = [
    "a custom displayName (not containing \"New Store\")",
    "a custom avatar (not the bundled openagent.png / casibase.png)",
    ">= 200 messages in the store",
    ">= 100 vectors in the store",
]


def publish(client: OpenAgentClient, settings: Settings, state: str) -> tuple[bool, str]:
    """Move the agent's publish state. Returns (ok, detail).

    `state` is "" (private), "Pending" (submit for review) or "Published". Signing in as
    the super admin `admin` bypasses the review gates; any other account hits them, which
    is why this returns the server's message instead of asserting success.
    """
    store = client.get("get-store", id=qualify(settings.agent))
    if not store:
        raise ApiError(f"agent {settings.agent} not found — run `provision` first")
    store = writable(store)
    store["publishState"] = state
    try:
        client.post("update-store", store, id=qualify(settings.agent))
    except ApiError as exc:
        return False, str(exc)
    return True, state or "Private"


def favorite(client: OpenAgentClient, settings: Settings, kind: str, *, want: bool = True) -> dict:
    """Star or watch the agent. `kind` is "star" or "watch".

    The endpoint **toggles**, so calling it twice undoes it — the act would report
    "star: off" on a second run. Current state is read first and the toggle only fires when
    it needs to, which makes the act idempotent.
    """
    # get-store-favorite-status answers {starred, starCount, watched, watchCount,
    # hasForked, forkCount, isOwner}.
    status = favorite_status(client, settings) or {}
    flag = {"star": "starred", "watch": "watched"}[kind]
    already = bool(status.get(flag))
    if already == want:
        return {"favorited": already, "count": status.get(f"{kind}Count"), "unchanged": True}
    return client.post(
        "toggle-store-favorite",
        {"type": kind, "storeOwner": OWNER, "storeName": settings.agent},
    ) or {}


def favorite_status(client: OpenAgentClient, settings: Settings) -> dict:
    return client.get(
        "get-store-favorite-status", storeOwner=OWNER, storeName=settings.agent
    ) or {}


def open_issue(client: OpenAgentClient, settings: Settings, title: str, content: str) -> dict:
    """File an issue against the agent and return the stored row.

    Three shapes to get right here, none of them guessable:
    - an issue's `store` is the **qualified** id "owner/name"; a bare store name is rejected
      with "id should be in the format of owner/name";
    - the server overwrites `owner` with the signed-in username, **and mints its own random
      `name`**, ignoring the one you send;
    - so the row has to be found by title afterwards — which is also what makes it usable
      as a comment target ("<owner>/<name>").
    """
    for row in issues(client, settings):  # idempotent: don't file the same issue twice
        if row.get("title") == title:
            return row
    client.post(
        "add-issue",
        {
            "owner": OWNER,
            "name": f"issue-{secrets.token_hex(4)}",  # ignored by the server
            "store": qualify(settings.agent),
            "title": title,
            "content": content,
            "status": "Open",
        },
    )
    rows = issues(client, settings)
    for row in rows:
        if row.get("title") == title:
            return row
    return rows[0] if rows else {}


def comment(client: OpenAgentClient, settings: Settings, target_type: str, target_key: str, content: str) -> str:
    """Add a comment. Comments are generic over a target:

        targetType "agenthub" + targetKey "<owner>/<store>"  → the agent's hub page
        targetType "issue"    + targetKey "<owner>/<issue>"   → an issue thread

    Threading uses parentOwner/parentName (a reply) and rootOwner/rootName (the thread),
    so leaving them empty makes this a top-level comment. `owner` is forced to the signed-in
    user server-side, and the content is length-checked and normalized.
    """
    name = f"comment-{secrets.token_hex(4)}"
    client.post(
        "add-comment",
        {
            "owner": OWNER,
            "name": name,
            "targetType": target_type,
            "targetKey": target_key,
            "content": content,
        },
    )
    return name


def comments(client: OpenAgentClient, target_type: str, target_key: str) -> list[dict]:
    rows = client.get("get-comments", targetType=target_type, targetKey=target_key)
    if isinstance(rows, dict):  # paginated builds wrap the page
        rows = rows.get("comments") or rows.get("data") or []
    return rows or []


def issues(client: OpenAgentClient, settings: Settings) -> list[dict]:
    return client.get("get-issues", store=qualify(settings.agent)) or []


def insights(client: OpenAgentClient, settings: Settings, period: str = PERIOD) -> dict:
    """The whole Insights suite in one shot. Each tab is its own endpoint; any that a
    given build does not answer is reported rather than silently dropped."""
    scoped = {"owner": OWNER, "storeName": settings.agent}
    tabs: list[tuple[str, str, dict]] = [
        ("summary (pulse)", "get-store-insights-summary", scoped),
        ("contributors", "get-store-contributors", {**scoped, "topN": 5}),
        ("word cloud", "get-store-word-cloud", {"storeName": settings.agent}),
        ("traffic", "get-store-traffic", scoped),
        ("cost series", "get-store-cost-series", scoped),
        ("security", "get-store-security", scoped),
    ]
    out: dict[str, object] = {}
    for label, endpoint, params in tabs:
        try:
            out[label] = client.get(endpoint, period=period, **params)
        except ApiError as exc:
            out[label] = {"error": str(exc)}
    return out


def security(client: OpenAgentClient, settings: Settings, period: str = PERIOD) -> dict:
    """The Security tab (v2.80.0) — a real posture audit, not a label.

    Returns a score/grade plus named checks, each with a status (pass/warn/fail), a severity
    and the evidence it used: content_moderation (are forbiddenWords set?),
    file_upload_policy, public_exposure (is it published?), tool_attack_surface (how many
    tools/skills/MCP servers are exposed?), prompt_secret_scan, api_key_exposure,
    access_control. Note the interplay with act 6: setting forbiddenWords flips
    content_moderation from warn to pass.
    """
    return client.get(
        "get-store-security", owner=OWNER, storeName=settings.agent, period=period
    ) or {}


def notifications(client: OpenAgentClient, limit: int = 10) -> list[dict]:
    """The per-user notification inbox added in v2.81.0. Hub events (stars, forks, issue
    activity) land here; the scanner that fills it runs on a ticker, so a just-made star
    may not have arrived yet."""
    rows, _ = client.get2("get-user-notifications", p=1, pageSize=limit)
    if isinstance(rows, dict):  # some builds wrap the page in an object
        rows = rows.get("notifications") or rows.get("data") or []
    return rows or []


def hub_listing(client: OpenAgentClient) -> list[dict]:
    """Published agents, i.e. what the Hub page shows. Only publishState == "Published"
    rows appear here — which is what makes the publish step above observable."""
    return client.get("get-hub-stores") or []


def teardown(client: OpenAgentClient, settings: Settings) -> list[str]:
    """Remove the hub artefacts this act created (issues, and the comments on them)."""
    removed = []
    targets = [("agenthub", qualify(settings.agent))]
    for row in issues(client, settings):
        targets.append(("issue", qualify(row["name"], row.get("owner", OWNER))))
    for target_type, target_key in targets:
        for row in comments(client, target_type, target_key):
            if client.delete("comment", row["name"], row.get("owner", OWNER)):
                removed.append(f"comment/{row['name']}")
    for row in issues(client, settings):
        if client.delete("issue", row["name"]):
            removed.append(f"issue/{row['name']}")
    return removed
