"""Act 4 — a tiny MCP server holding Meridian's private shipment data.

OpenAgent connects to MCP servers over **StreamableHTTP** (or SSE) — its `Server`
entity is just {url, token, tools}, and `sync-mcp-tool` calls `tools/list` and stores
the result. So anything that speaks MCP over HTTP works; this module is the smallest
honest example: two tools over data no LLM could know.

Run it in its own terminal:

    openagent-demo mcp-serve            # http://127.0.0.1:14099/mcp

Needs the `mcp` extra:  pip install -e '.[mcp]'
"""

from __future__ import annotations

import json
from pathlib import Path

from .config import Settings

# What `test-mcp-server` invokes to prove the connection: a real tool call, not a ping.
TEST_CALL = '{"tool":"shipment_status","arguments":{"tracking_id":"MRD-40118"}}'


def _load(settings: Settings) -> dict:
    path = settings.examples_dir / "shipments.json"
    if not path.is_file():
        raise SystemExit(f"missing {path} — run from the demo directory")
    return json.loads(path.read_text(encoding="utf-8"))


def serve(settings: Settings) -> None:
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:  # pragma: no cover - optional extra
        raise SystemExit("the MCP act needs the `mcp` package:  pip install -e '.[mcp]'") from None

    data = _load(settings)
    shipments: dict[str, dict] = {s["tracking_id"]: s for s in data["shipments"]}

    server = FastMCP("meridian-shipments", host=settings.mcp_host, port=settings.mcp_port)

    @server.tool()
    def shipment_status(tracking_id: str) -> str:
        """Look up the live status of one Meridian shipment by its tracking id
        (format MRD-#####). Returns lane, current status, ETA, hours late and any
        incident code already attached to it."""
        shipment = shipments.get(tracking_id.strip().upper())
        if shipment is None:
            return json.dumps({"error": f"unknown tracking id {tracking_id}"})
        return json.dumps(shipment, ensure_ascii=False)

    @server.tool()
    def sla_breaches(region: str = "all") -> str:
        """List Meridian shipments currently past their SLA, optionally filtered by
        region (emea, apac, amer, or all). Sorted worst-first by hours late."""
        wanted = region.strip().lower()
        rows = [
            s
            for s in shipments.values()
            if s["hours_late"] > 0 and (wanted in ("all", "") or s["region"].lower() == wanted)
        ]
        rows.sort(key=lambda s: s["hours_late"], reverse=True)
        return json.dumps({"region": wanted or "all", "count": len(rows), "shipments": rows}, ensure_ascii=False)

    print(f"Meridian MCP server on http://{settings.mcp_host}:{settings.mcp_port}/mcp")
    print(f"tools: shipment_status, sla_breaches   ({len(shipments)} shipments loaded)")
    server.run(transport="streamable-http")


def register(client, settings: Settings) -> dict:
    """Point OpenAgent at the server, pull its tool list in, and attach it to the agent.

    `test-mcp-server` does a connect + tools/list round trip; `sync-mcp-tool` persists
    the tools (each with `isAllowed`, so individual tools can be switched off); setting
    `store.mcpServer` is what actually exposes them to the model.
    """
    from .client import qualify

    server = {
        "owner": "admin",
        "name": settings.mcp_server,
        "displayName": "Meridian shipment MCP",
        "url": settings.mcp_url,
        "token": "",  # sent as a Bearer header when set
        "tools": [],
        # test-mcp-server actually *invokes* this call, so the probe is a real round trip.
        "testContent": TEST_CALL,
    }
    client.upsert("server", server)
    probe = client.post("test-mcp-server", server)  # raises if the server is down
    client.post("sync-mcp-tool", server, id=qualify(settings.mcp_server))
    synced = client.get("get-server", id=qualify(settings.mcp_server)) or {}
    attach(client, settings, settings.mcp_server)
    return {"probe": probe, "tools": synced.get("tools") or []}


def attach(client, settings: Settings, server_name: str) -> None:
    """Wire (or unwire) the MCP server on the agent.

    Worth knowing: a store pointing at an unreachable MCP server fails *every* turn —
    the loop builds its tool set before generating, and a dead connection is fatal there.
    So the demo only attaches after a successful probe, and detaches on failure.
    """
    from .client import qualify, writable

    store = client.get("get-store", id=qualify(settings.agent)) or {}
    if not store or store.get("mcpServer") == server_name:
        return
    store = writable(store)
    store["mcpServer"] = server_name
    client.post("update-store", store, id=qualify(settings.agent))
