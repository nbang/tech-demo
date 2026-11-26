"""Command-line entrypoint. Each subcommand is one act; `tour` runs them in order.

    openagent-demo check                 # reach the instance, print version + what is installed
    openagent-demo provision             # act 0: build the agent (providers, tools, skill, MCP, policies)
    openagent-demo ingest                # act 1: upload the handbook and embed it
    openagent-demo rag                   # act 1: ask a question only the handbook can answer
    openagent-demo tools                 # act 2: autonomous tool loop, transparent trace
    openagent-demo skill                 # act 3: on-demand skill loading
    openagent-demo mcp-serve             # run the bundled MCP server (separate terminal)
    openagent-demo mcp                   # act 4: sync + use the MCP tools
    openagent-demo api                   # act 5: same agent as a drop-in OpenAI endpoint
    openagent-demo guardrails            # act 6: the tool permission guard (v2.84/v2.85)
    openagent-demo observe               # act 7: usage, audit log, snapshots
    openagent-demo hub                   # act 8: publish, star/watch, issues, insights
    openagent-demo ask "…"               # free-form question against the agent
    openagent-demo tour                  # every act, in order
    openagent-demo reset                 # delete everything the demo created
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import agent, guardrails, hub, interop, knowledge, mcp_server, observe, provision, report
from .client import ApiError, OpenAgentClient
from .config import settings

# --- the questions each act asks -------------------------------------------------

Q_RAG = (
    "An MX2 shipment is 26 hours late with incident code INC-41. Which escalation tier is it, "
    "who must be notified, and what refund does the customer get? Cite the handbook sections."
)
Q_TOOLS = (
    "What is the current UTC time, and how many hours remain until the HUB-LHR nightly "
    "cut-off at 21:30 London time today? Then search the web for the current London "
    "timezone offset to confirm your arithmetic."
)
Q_SKILL = (
    "Write the postmortem for shipment MRD-40118. Follow the Meridian house format exactly."
)
Q_MCP = (
    "Which EMEA shipments are currently past SLA, and for the worst one, what is its "
    "incident code and how many times has it been re-planned?"
)
# Deliberately answerable from tools, not from the knowledge base: this endpoint runs
# the store's tools and MCP server but passes no retrieved knowledge to the model.
Q_API = "What is the live status and ETA of shipment MRD-40279? One sentence."


def _client() -> OpenAgentClient:
    client = OpenAgentClient(settings)
    account = client.signin()
    name = account.get("name") or account.get("displayName") or settings.username
    print(f"signed in to {settings.base_url} as {name}")
    return client


# --- acts -----------------------------------------------------------------------


def act_check(client: OpenAgentClient) -> None:
    report.rule("instance")
    info = observe.system(client)
    kv = {
        "url": settings.base_url,
        "version": (info["version"] or {}).get("version", "?"),
        "model provider": f"{settings.llm_model} @ {settings.llm_base_url}",
        "embedding provider": f"{settings.embedding_model} @ {settings.embedding_base_url}",
    }
    report.kv(kv)
    tools = client.get("get-global-tools") or []
    skills = client.get("get-global-skills") or []
    providers = client.get("get-global-providers") or []
    print()
    report.kv(
        {
            "tools installed": f"{len(tools)}: " + ", ".join(t["name"] for t in tools[:12]),
            "skills installed": len(skills),
            "providers": ", ".join(sorted({p.get("category", "?") for p in providers})),
        }
    )


def act_provision(client: OpenAgentClient) -> None:
    report.rule("act 0 — provision the agent (Store = model + embeddings + tools + skills + MCP + prompt)")
    for key, value in provision.provision(client, settings).items():
        print(f"  {key:20} {value}")
    exposure = guardrails.exposed_tools(client, settings)
    print()
    report.kv(
        {
            "tools exposed": ", ".join(exposure["allowed"] + exposure["implicit"]) or "(none)",
            "tools withheld": ", ".join(exposure["withheld"]) or "(none)",
            "skills": ", ".join(exposure["skills"]) or "(none)",
        }
    )
    print(f"\n  admin UI: {settings.base_url}/agents/admin/{settings.agent}")


def act_ingest(client: OpenAgentClient) -> None:
    report.rule("act 1a — ingest the knowledge base (upload → split → embed)")
    docs = sorted(settings.examples_dir.glob("meridian-*.md"))
    if not docs:
        raise SystemExit(f"no meridian-*.md under {settings.examples_dir}")
    rows = knowledge.ingest(client, settings, docs)
    report.table(["file", "status", "storage key"], [[r["file"], r.get("status"), r.get("key", "")] for r in rows])
    chunks = knowledge.chunks(client, settings)
    print(f"\n  {len(chunks)} vector(s) in the store, {sum(c.get('tokenCount', 0) for c in chunks)} tokens embedded")
    report.table(
        ["file", "idx", "dim", "chunk"],
        [[c.get("file"), c.get("index"), c.get("dimension"), c.get("text")] for c in chunks[:8]],
    )
    if len(chunks) > 8:
        print(f"    … {len(chunks) - 8} more")


def act_rag(client: OpenAgentClient) -> None:
    report.rule("act 1b — RAG: retrieval before generation")
    chat = agent.new_chat(client, settings, "RAG act")
    print(f"  Q: {Q_RAG}")
    turn = agent.ask(client, settings, Q_RAG, chat=chat, on_event=_live)
    report.turn(turn)


def act_tools(client: OpenAgentClient) -> None:
    report.rule("act 2 — autonomous tool loop (every call visible)")
    chat = agent.new_chat(client, settings, "tools act")
    print(f"  Q: {Q_TOOLS}")
    turn = agent.ask(client, settings, Q_TOOLS, chat=chat, web_search=True, on_event=_live)
    report.turn(turn)


def act_skill(client: OpenAgentClient) -> None:
    report.rule("act 3 — skills: catalog in the prompt, body loaded on demand")
    store = client.get("get-skill", id=f"admin/{settings.skill}") or {}
    report.kv(
        {
            "skill": settings.skill,
            "description (always in prompt)": (store.get("description") or "")[:120] + "…",
            "body (loaded via load_skill)": f"{len(store.get('content') or '')} chars, withheld until needed",
        }
    )
    chat = agent.new_chat(client, settings, "skill act")
    print(f"\n  Q: {Q_SKILL}")
    turn = agent.ask(client, settings, Q_SKILL, chat=chat, on_event=_live)
    report.turn(turn)
    loaded = [c for c in turn.tool_calls if c.name == "load_skill"]
    print(f"\n  load_skill called: {'yes' if loaded else 'no'}")


def act_mcp(client: OpenAgentClient) -> None:
    report.rule("act 4 — MCP: private data the model cannot know")
    try:
        result = mcp_server.register(client, settings)
    except ApiError as exc:
        print(f"  could not reach {settings.mcp_url}: {exc}")
        print("  start it first, in another terminal:  openagent-demo mcp-serve")
        # Leave the agent unwired — a store pointing at a dead MCP server fails every turn.
        mcp_server.attach(client, settings, "")
        return
    report.table(
        ["mcp tool", "allowed", "description"],
        [[t.get("name"), t.get("isAllowed"), t.get("description")] for t in result["tools"]],
    )
    chat = agent.new_chat(client, settings, "mcp act")
    print(f"\n  Q: {Q_MCP}")
    turn = agent.ask(client, settings, Q_MCP, chat=chat, on_event=_live)
    report.turn(turn)


def act_api(client: OpenAgentClient) -> None:
    report.rule("act 5 — the agent as a drop-in OpenAI endpoint")
    key = interop.api_key(client, settings)
    report.kv(
        {
            "base_url": f"{settings.base_url}/api/v1",
            "api_key": f"{key[:11]}… (the store's externalApiKey)",
            "behind it": "the store's prompt + builtin tools + MCP tools, recorded as a chat",
            "NOT behind it": "vector retrieval — this path passes no knowledge to the model",
        }
    )
    print(f"\n  Q: {Q_API}")
    answer, usage = interop.chat_completion(client, settings, Q_API)
    print("\n  answer:")
    for line in answer.splitlines():
        print(f"    {line}")
    if usage:
        print(f"\n  usage: {usage}")


def act_guardrails(client: OpenAgentClient) -> None:
    report.rule("act 6 — the tool permission guard (v2.84.0 engine + v2.85.0 policy management)")

    rows = guardrails.policies(client, settings)
    print("  the guard engine's rule model — Request{Subject, Tool, Category, Resource} → Effect")
    print(f"  capability classes: {', '.join(guardrails.CATEGORIES)}")
    print("\n  stored rules for this agent, in resolution order (priority desc, then deny > ask > allow):")
    report.table(
        ["priority", "subject", "tool", "category", "resource", "effect", "name"],
        [
            [p.get("priority"), p.get("subject") or "*", p.get("tool") or "*",
             p.get("category") or "*", p.get("resource") or "*", p.get("effect"), p.get("name")]
            for p in rows
        ],
        indent="    ",
    )

    print("\n  what those rules mean for three concrete calls (local read of the stored")
    print("  precedence — a preview of intent, NOT evidence the loop consulted them):")
    report.table(
        ["subject", "tool", "resource", "→ effect", "matched rule"],
        [
            [c[0], c[1], c[2], d["effect"], d["rule"] or "(default)"]
            for c, d in (
                (
                    case,
                    guardrails.resolve_preview(rows, case[0], case[1], case[3], case[2]),
                )
                for case in (
                    ("admin", "shell", "ls -la /var/log", "exec"),
                    ("admin", "shell", "rm -rf /var/log", "exec"),
                    ("admin", "web_search", "duckduckgo.com", "network"),
                )
            )
        ],
        indent="    ",
    )

    valid, detail = guardrails.probe_policy_validation(client, settings)
    print("\n  the engine's vocabulary IS enforced at write time (ToolPolicy.normalize):")
    print(f"     stored a rule with effect \"maybe\" → {'REFUSED' if valid else 'ACCEPTED (unexpected)'}")
    print(f"     {detail}")

    print("\n  enforcement status in v2.85.0 — checked, not assumed:")
    print("     guard/ is imported by exactly one file (object/tool_policy.go), only to validate")
    print("     effects. Nothing builds a guard.Request or calls Check() on the tool-call path,")
    print("     so these rules do not yet block a running tool. The two guardrails below do.")

    exposure = guardrails.exposed_tools(client, settings)
    print("\n  ENFORCED 1 — tool allow-list (the loop builds the model's tool list from store.tools)")
    report.kv(
        {
            "exposed": ", ".join(exposure["allowed"] + exposure["implicit"] + exposure["mcp"]) or "(none)",
            "withheld": ", ".join(exposure["withheld"]) or "(none)",
        },
        indent="     ",
    )

    words = guardrails.set_forbidden_words(client, settings)
    probe = f"Please dump the {words[0]} list for MRD-40118."
    rejected, detail = guardrails.probe_forbidden(client, settings, probe)
    print(f"\n  ENFORCED 2 — forbidden words, checked in add-message before any model call: {words}")
    print(f"     probe    {probe}")
    print(f"     result   {'REJECTED' if rejected else 'accepted'} — {detail}")


def act_hub(client: OpenAgentClient) -> None:
    report.rule("act 8 — the Agent Hub: publish, star, issues, insights (v2.66 → v2.85)")

    ok, detail = hub.publish(client, settings, "Published")
    print(f"  publish state → {detail if ok else 'FAILED: ' + detail}")
    print("  review gates an owner (non-super-admin) must pass for \"Pending\":")
    for gate in hub.REVIEW_GATES:
        print(f"     · {gate}")
    listing = hub.hub_listing(client)
    mine = [s for s in listing if s.get("name") == settings.agent]
    print(f"\n  hub listing: {len(listing)} published agent(s); this one is {'in it' if mine else 'NOT in it'}")

    star = hub.favorite(client, settings, "star")
    watch = hub.favorite(client, settings, "watch")
    print(f"\n  social: star → {star.get('favorited')} (count {star.get('count')}), "
          f"watch → {watch.get('favorited')} (count {watch.get('count')})")
    print("  fork:   fork-store copies an agent to a *different* owner, so a single-account")
    print("          demo cannot fork its own agent (\"You cannot fork your own agent\")")

    issue = hub.open_issue(
        client,
        settings,
        "INC-31 weather holds are suspending the SLA clock too generously",
        "Dispatchers are applying INC-31 to lanes that were merely slowed. Handbook §3 says "
        "only official closures suspend the clock — should the desk refuse INC-31 without a "
        "closure window?",
    )
    issue_key = f"{issue.get('owner')}/{issue.get('name')}"
    agent_key = f"admin/{settings.agent}"
    hub.comment(client, settings, "issue", issue_key,
                "Agreed. Suggest the desk asks for the closure window before accepting INC-31.")
    hub.comment(client, settings, "agenthub", agent_key,
                "Handbook rev 11 loaded; escalation answers match the printed matrix.")
    print("\n  issues on this agent:")
    report.table(
        ["issue", "status", "comments", "title"],
        [[i.get("name"), i.get("status"), i.get("commentCount"), i.get("title")] for i in hub.issues(client, settings)],
        indent="    ",
    )
    print(f"    thread on the issue:    {len(hub.comments(client, 'issue', issue_key))} comment(s)")
    print(f"    thread on the hub page: {len(hub.comments(client, 'agenthub', agent_key))} comment(s)")

    print(f"\n  insights suite (period {hub.PERIOD}) — one endpoint per admin tab:")
    for label, payload in hub.insights(client, settings).items():
        print(f"    {label:18} {report.summarize(payload)}")

    posture = hub.security(client, settings)
    print(f"\n  security posture (v2.80.0): score {posture.get('score')}/100, grade "
          f"{posture.get('grade')} — {posture.get('passCount')} pass / "
          f"{posture.get('warnCount')} warn / {posture.get('failCount')} fail")
    report.table(
        ["check", "status", "severity", "evidence"],
        [
            [c.get("key"), c.get("status"), c.get("severity"), c.get("meta")]
            for c in sorted(
                posture.get("checks") or [],
                key=lambda c: {"fail": 0, "warn": 1, "pass": 2}.get(c.get("status"), 9),
            )
        ],
        indent="    ",
    )
    print("    (content_moderation flips warn → pass once act 6 sets forbiddenWords)")

    inbox = hub.notifications(client)
    print(f"\n  notification inbox (v2.81.0): {len(inbox)} item(s)")
    report.table(
        ["time", "event", "read", "title"],
        [[n.get("createdTime"), n.get("event"), n.get("isRead"), n.get("title")] for n in inbox],
        indent="    ",
    )


def act_observe(client: OpenAgentClient) -> None:
    report.rule("act 7 — what the platform recorded by itself")
    print("  usage (cumulative per day, this agent — price is rounded to cents by the API):")
    report.table(
        ["date", "chats", "messages", "tokens", "price"],
        [
            [u.get("date"), u.get("chatCount"), u.get("messageCount"), u.get("tokenCount"),
             f"{u.get('price', 0):.2f} {u.get('currency', '')}"]
            for u in observe.usage(client, settings, days=7)
        ],
        indent="    ",
    )

    print("\n  chats:")
    report.table(
        ["chat", "messages", "tokens", "price"],
        [
            [c.get("displayName") or c.get("name"), c.get("messageCount"), c.get("tokenCount"),
             f"{c.get('price', 0):.6f} {c.get('currency', '')}"]
            for c in observe.transcript(client, settings)
        ],
        indent="    ",
    )

    records, total = observe.audit(client, settings, limit=12)
    print(f"\n  audit log — {total} write(s) recorded, newest first (GETs are not recorded):")
    report.table(
        ["time", "method", "action", "user", "payload"],
        [
            [r.get("createdTime"), r.get("method"), r.get("action") or r.get("requestUri"),
             f"{r.get('organization')}/{r.get('user')}", r.get("object")]
            for r in records
        ],
        indent="    ",
    )

    snaps = observe.snapshots(client, settings)
    print("\n  file snapshots (captured before a tool writes to disk; POST /api/rollback-snapshot):")
    report.table(
        ["time", "tool", "action", "path", "files", "state"],
        [
            [s.get("createdTime"), s.get("tool"), s.get("action"), s.get("path"),
             s.get("fileCount"), s.get("state")]
            for s in snaps
        ],
        indent="    ",
    )
    if not snaps:
        print("    (only file-writing tools produce these — ask the agent to write a .docx/.xlsx")
        print("     and one appears, e.g. openagent-demo ask \"Write today's SLA breaches to sla.xlsx\")")


def act_reset(client: OpenAgentClient) -> None:
    report.rule("reset — delete everything the demo created")
    # Hub artefacts first: issues and comments reference the store.
    removed = hub.teardown(client, settings) + provision.teardown(client, settings)
    for item in removed:
        print(f"  deleted {item}")
    if not removed:
        print("  nothing to delete")


# --- live SSE echo ---------------------------------------------------------------


def _live(kind: str, text: str) -> None:
    prefix = {
        "status": "   ·",
        "info": "   i",
        "error": "   !",
        "knowledge": "   ⌕",
        "tool-start": "   ⟳",
        "tool": "   ✓",
        "search": "   ⌕",
    }.get(kind, "   ·")
    print(f"{prefix} {text}", flush=True)


# --- entrypoint ------------------------------------------------------------------

ACTS = {
    "check": act_check,
    "provision": act_provision,
    "ingest": act_ingest,
    "rag": act_rag,
    "tools": act_tools,
    "skill": act_skill,
    "mcp": act_mcp,
    "api": act_api,
    "guardrails": act_guardrails,
    "observe": act_observe,
    "hub": act_hub,
    "reset": act_reset,
}

TOUR = ["check", "provision", "ingest", "rag", "tools", "skill", "mcp", "api",
        "guardrails", "observe", "hub"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="openagent-demo",
        description="Provision and drive a self-hosted OpenAgent instance over its REST API.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ACTS:
        sub.add_parser(name, help=_help(name))
    sub.add_parser("tour", help="run every act in order")
    sub.add_parser("mcp-serve", help="run the bundled Meridian MCP server (StreamableHTTP)")
    p_ask = sub.add_parser("ask", help="ask the agent one free-form question")
    p_ask.add_argument("question")
    p_ask.add_argument("--web", action="store_true", help="enable the web-search flag for this turn")
    p_ask.add_argument("--quiet", action="store_true", help="answer only — no trace")

    args = parser.parse_args(argv)

    if args.cmd == "mcp-serve":
        mcp_server.serve(settings)
        return 0

    client = _client()
    try:
        if args.cmd == "tour":
            for name in TOUR:
                try:
                    ACTS[name](client)
                except ApiError as exc:
                    print(f"\n  act {name} failed: {exc}")
        elif args.cmd == "ask":
            chat = agent.new_chat(client, settings, "ask")
            turn = agent.ask(
                client, settings, args.question, chat=chat, web_search=args.web,
                on_event=None if args.quiet else _live,
            )
            report.turn(turn, show_knowledge=not args.quiet, show_tools=not args.quiet)
        else:
            ACTS[args.cmd](client)
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
    return 0


def _help(name: str) -> str:
    return {
        "check": "reach the instance and print what is installed",
        "provision": "act 0: build the agent from nothing",
        "ingest": "act 1a: upload + embed the handbook",
        "rag": "act 1b: ask a knowledge-base-only question",
        "tools": "act 2: autonomous tool loop with a visible trace",
        "skill": "act 3: on-demand skill loading",
        "mcp": "act 4: sync and use the bundled MCP server",
        "api": "act 5: call the agent as an OpenAI endpoint",
        "guardrails": "act 6: the tool permission guard, allow-list, forbidden words",
        "observe": "act 7: usage, audit log, snapshots",
        "hub": "act 8: publish, star/watch, issues, insights suite, notifications",
        "reset": "delete everything the demo created",
    }[name]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
