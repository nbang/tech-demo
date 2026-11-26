"""Driving the agent loop and rendering it transparently.

One turn is three calls:

    POST /api/add-chat            (once per conversation)
    POST /api/add-message         user text; OpenAgent auto-creates the empty AI reply
    GET  /api/get-message-answer  SSE — the loop narrates itself here

The SSE frames are the interesting part. OpenAgent emits:

    status      what the loop is doing ("Searching knowledge base", "Generating answer with …")
    vector      the knowledge chunks retrieved for this question, with similarity scores
    tool-start  a tool call is starting (name)
    tool-delta  incremental tool-call arguments as the model streams them
    tool        the finished call: name, arguments, and the tool's return value
    search      web-search results pulled into context
    reason      reasoning-model thinking tokens
    message     answer text deltas
    myinfo      advisory notes (e.g. "no embedding model configured")
    myerror     the turn failed
    chat        updated chat row (token count, price)
    end         done
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from .client import ApiError, Event, OpenAgentClient, qualify
from .config import OWNER, Settings


@dataclass
class ToolCall:
    name: str
    arguments: str = ""
    result: str = ""
    failed: bool = False


@dataclass
class Turn:
    """Everything the loop reported for one question."""

    question: str
    answer: str = ""
    reasoning: str = ""
    statuses: list[str] = field(default_factory=list)
    knowledge: list[dict] = field(default_factory=list)  # {vector, score, text}
    tool_calls: list[ToolCall] = field(default_factory=list)
    search_results: list[dict] = field(default_factory=list)
    info: list[str] = field(default_factory=list)
    error: str = ""
    token_count: int = 0
    price: float = 0.0
    currency: str = ""
    chat: str = ""
    message: str = ""


def new_chat(client: OpenAgentClient, settings: Settings, display_name: str) -> str:
    """Create a conversation bound to the demo agent, and return its name."""
    name = f"chat-{settings.agent}-{_short_id()}"
    client.post(
        "add-chat",
        {
            "owner": OWNER,
            "name": name,
            "displayName": display_name,
            "store": settings.agent,
            "modelProvider": settings.model_provider,
            "category": "Default",
            "user": settings.username,
            "type": "AI",
            "needTitle": False,
        },
    )
    return name


def ask(
    client: OpenAgentClient,
    settings: Settings,
    question: str,
    *,
    chat: str,
    web_search: bool = False,
    on_event: Callable[[str, str], None] | None = None,
) -> Turn:
    """Send one question and consume the whole agent loop.

    `on_event(kind, text)` is called as things happen so a CLI can print live.
    """
    turn = Turn(question=question, chat=chat)
    emit = on_event or (lambda kind, text: None)

    user_message = f"message-{_short_id()}"
    client.post(
        "add-message",
        {
            "owner": OWNER,
            "name": user_message,
            "store": settings.agent,
            "chat": chat,
            "user": settings.username,
            "author": settings.username,
            "text": question,
            "webSearchEnabled": web_search,
        },
    )

    # add-message creates the AI reply for us: same chat, replyTo = our message, empty text.
    pending = _pending_answer(client, chat, user_message)
    turn.message = pending

    knowledge_by_id: dict[str, dict] = {}
    partial_tool: ToolCall | None = None

    for event in client.stream("get-message-answer", id=qualify(pending)):
        if event.name == "status":
            turn.statuses.append(event.data)
            emit("status", event.data)
        elif event.name == "myinfo":
            turn.info.append(event.data)
            emit("info", event.data)
        elif event.name == "myerror":
            turn.error = event.data
            emit("error", event.data)
            break
        elif event.name == "vector":
            # []VectorScore — {vector, score}. The chunk text lives in the Vector row.
            for row in event.json() or []:
                name = row.get("vector", "")
                knowledge_by_id[name] = {"vector": name, "score": row.get("score", 0.0), "text": ""}
            emit("knowledge", f"{len(knowledge_by_id)} chunk(s) retrieved")
        elif event.name == "tool-start":
            # ToolCall — {name, arguments, content, isError}; content is empty here.
            payload = event.json() or {}
            partial_tool = ToolCall(name=payload.get("name") or event.data)
            emit("tool-start", partial_tool.name)
        elif event.name == "tool-delta":
            # ToolCallDelta — {index, id, name, argumentsDelta}
            if partial_tool is not None:
                partial_tool.arguments += (event.json() or {}).get("argumentsDelta", "") or ""
        elif event.name == "tool":
            payload = event.json() or {}
            call = ToolCall(
                name=payload.get("name", "?"),
                arguments=_pretty(payload.get("arguments")),
                result=_pretty(payload.get("content")),
            )
            call.failed = bool(payload.get("isError"))
            turn.tool_calls.append(call)
            partial_tool = None
            arrow = "✗" if call.failed else "→"
            emit("tool", f"{call.name}({_one_line(call.arguments)}) {arrow} {_one_line(call.result)}")
        elif event.name == "search":
            for row in event.json() or []:
                turn.search_results.append(row)
            emit("search", f"{len(turn.search_results)} web result(s)")
        elif event.name == "reason":
            turn.reasoning += (event.json() or {}).get("text", "")
        elif event.name == "message":
            turn.answer += (event.json() or {}).get("text", "")
        elif event.name == "chat":
            row = event.json() or {}
            turn.token_count = row.get("tokenCount", turn.token_count)
            turn.price = row.get("price", turn.price)
            turn.currency = row.get("currency", turn.currency)
        elif event.name == "end":
            break

    turn.knowledge = sorted(knowledge_by_id.values(), key=lambda k: k["score"], reverse=True)

    # The persisted message is the source of truth: it carries the final text, the
    # per-message token/price accounting and the tool-call log the UI renders.
    stored = client.get("get-message", id=qualify(pending)) or {}
    if stored.get("text"):
        turn.answer = stored["text"]
    if stored.get("errorText"):
        turn.error = turn.error or stored["errorText"]
    turn.token_count = stored.get("tokenCount") or turn.token_count
    turn.price = stored.get("price") or turn.price
    turn.currency = stored.get("currency") or turn.currency
    if not turn.tool_calls:
        turn.tool_calls = [
            ToolCall(
                name=tc.get("name", "?"),
                arguments=_pretty(tc.get("arguments")),
                result=_pretty(tc.get("content")),
                failed=bool(tc.get("isError")),
            )
            for tc in stored.get("toolCalls") or []
        ]
    if not turn.knowledge:
        turn.knowledge = [
            {"vector": vs.get("vector", ""), "score": vs.get("score", 0.0), "text": ""}
            for vs in stored.get("vectorScores") or []
        ]
    hydrate_knowledge(client, turn)
    return turn


def hydrate_knowledge(client: OpenAgentClient, turn: Turn) -> None:
    """The `vector` event carries only (vector, score) — fetch each chunk's text so the
    retrieval step can actually be inspected."""
    for item in turn.knowledge:
        if item.get("text") or not item.get("vector"):
            continue
        try:
            row = client.get("get-vector", id=qualify(item["vector"])) or {}
        except ApiError:
            continue
        item["text"] = row.get("text", "")
        item["file"] = row.get("file", "")


def _pending_answer(client: OpenAgentClient, chat: str, reply_to: str) -> str:
    """Find the empty AI message OpenAgent created for our question."""
    messages = client.get("get-messages", chat=chat) or []
    for message in reversed(messages):
        if message.get("author") == "AI" and message.get("replyTo") == reply_to:
            return message["name"]
    raise ApiError(f"no pending AI message found in chat {chat} replying to {reply_to}")


def _pretty(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        try:
            return json.dumps(json.loads(value), ensure_ascii=False)
        except (json.JSONDecodeError, TypeError):
            return value
    return json.dumps(value, ensure_ascii=False)


def _one_line(text: str, limit: int = 160) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _short_id() -> str:
    import secrets

    return secrets.token_hex(4)
