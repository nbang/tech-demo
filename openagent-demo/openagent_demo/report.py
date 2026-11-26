"""Plain-text rendering. No dependencies — the point is to read the API, not to be pretty."""

from __future__ import annotations

from typing import Sequence

from .agent import Turn

WIDTH = 96


def rule(title: str = "") -> None:
    if not title:
        print("-" * WIDTH)
        return
    print(f"\n{'=' * WIDTH}\n{title}\n{'=' * WIDTH}")


def kv(pairs: dict, indent: str = "  ") -> None:
    if not pairs:
        return
    pad = max(len(str(k)) for k in pairs)
    for key, value in pairs.items():
        print(f"{indent}{str(key).ljust(pad)}  {value}")


def table(headers: Sequence[str], rows: Sequence[Sequence[object]], indent: str = "  ") -> None:
    if not rows:
        print(f"{indent}(none)")
        return
    cells = [[_cell(c) for c in row] for row in rows]
    widths = [
        max(len(str(headers[i])), *(len(row[i]) for row in cells)) if cells else len(str(headers[i]))
        for i in range(len(headers))
    ]
    print(indent + " | ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers)))
    print(indent + "-+-".join("-" * w for w in widths))
    for row in cells:
        print(indent + " | ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def summarize(payload: object, limit: int = 74) -> str:
    """One-line gist of an arbitrary JSON payload — for the insights tabs, whose shapes
    differ per endpoint and are not worth six bespoke renderers."""
    if payload is None:
        return "(no data)"
    if isinstance(payload, dict):
        if "error" in payload:
            return f"error: {_cell(payload['error'], limit)}"
        if not payload:
            return "(empty)"
        # Every insights endpoint echoes the window back; that is not the interesting part.
        boilerplate = {"period", "startTime", "endTime", "owner", "storeName"}
        parts = []
        for key, value in payload.items():
            if key in boilerplate:
                continue
            if isinstance(value, (list, tuple)):
                parts.append(f"{key}[{len(value)}]")
            elif isinstance(value, dict):
                parts.append(f"{key}{{{len(value)}}}")
            else:
                parts.append(f"{key}={value}")
        return _cell(", ".join(parts), limit) if parts else "(window echo only)"
    if isinstance(payload, (list, tuple)):
        return f"{len(payload)} row(s)" + (f" e.g. {_cell(payload[0], limit - 14)}" if payload else "")
    return _cell(payload, limit)


def _cell(value: object, limit: int = 58) -> str:
    text = " ".join(str("" if value is None else value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def turn(result: Turn, *, show_knowledge: bool = True, show_tools: bool = True) -> None:
    """Render one agent turn: what it retrieved, what it called, what it said."""
    if result.error:
        print(f"\n  ERROR  {result.error}")
        return

    if show_knowledge and result.knowledge:
        print(f"\n  knowledge retrieved ({len(result.knowledge)} chunk(s), cosine similarity):")
        table(
            ["score", "file", "chunk"],
            [[f"{k['score']:.3f}", k.get("file", ""), k.get("text", "")] for k in result.knowledge],
            indent="    ",
        )

    if show_tools and result.tool_calls:
        print(f"\n  tool calls ({len(result.tool_calls)}):")
        for index, call in enumerate(result.tool_calls, 1):
            mark = "FAILED" if call.failed else "ok"
            print(f"    {index}. {call.name}  [{mark}]")
            print(f"       args   {_cell(call.arguments, 200)}")
            print(f"       result {_cell(call.result, 200)}")

    if result.search_results:
        print(f"\n  web results ({len(result.search_results)}):")
        table(
            ["#", "title", "url"],
            [[r.get("index", ""), r.get("title", ""), r.get("url", "")] for r in result.search_results],
            indent="    ",
        )

    print("\n  answer:")
    for line in (result.answer or "(empty)").splitlines():
        print(f"    {line}")
    if not result.answer and result.tool_calls:
        # Seen with small instruct models: they call tools, get results, then stop
        # instead of writing the closing message. The loop and the trace are fine —
        # the model is. Use a stronger tool-calling model for the narrative answer.
        print(
            f"    ↑ the model ran {len(result.tool_calls)} tool call(s) and then finished without\n"
            "      emitting a final message. The trace above is the real work it did."
        )

    cost = f"{result.price:.6f} {result.currency}" if result.price else "0"
    print(f"\n  accounting: {result.token_count} tokens, {cost}")
    if result.statuses:
        print(f"  loop stages: {' → '.join(dict.fromkeys(result.statuses))}")
