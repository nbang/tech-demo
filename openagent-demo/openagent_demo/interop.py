"""Act 5 — the agent as a drop-in OpenAI endpoint.

A Store's `externalApiKey` turns the agent — its prompt, its tool set, its MCP server —
into an OpenAI-compatible model:

    POST /api/v1/chat/completions      Authorization: Bearer <store externalApiKey>

OpenAgent looks the key up (`GetStoreByApiKey`), runs the tool loop behind it, and
persists the exchange as a normal chat + messages, so it still shows in the dashboards.
Point the stock `openai` SDK at it and nothing downstream needs to know.

**One real asymmetry, worth knowing before you rely on it:** this path is not identical
to the chat path. `chatCompletionsViaStore` passes an empty knowledge slice to the model
— it runs the store's prompt, builtin tools and MCP tools, but it does **not** do vector
retrieval. So a question that only the knowledge base can answer will be answered here
without the knowledge base. Use `get-message-answer` when you need RAG.

The same endpoint also accepts a *Provider's* externalApiKey, which bypasses the store
and proxies straight to that model with no tools and no recording — handy as a plain
gateway. This act uses the store key, because that is the interesting half.
"""

from __future__ import annotations

from .client import ApiError, OpenAgentClient, qualify
from .config import Settings


def api_key(client: OpenAgentClient, settings: Settings) -> str:
    store = client.get("get-store", id=qualify(settings.agent)) or {}
    key = store.get("externalApiKey")
    if not key:
        raise ApiError(f"agent {settings.agent} has no externalApiKey — run `provision` first")
    return key


def chat_completion(client: OpenAgentClient, settings: Settings, question: str, *, stream: bool = False):
    """Call the agent through the OpenAI SDK. Returns (answer, usage_dict)."""
    try:
        from openai import OpenAI
    except ImportError:  # pragma: no cover - dependency is declared, guard is for clarity
        raise SystemExit("this act needs the openai SDK:  pip install -e .") from None

    sdk = OpenAI(base_url=f"{settings.base_url}/api/v1", api_key=api_key(client, settings), timeout=settings.timeout)

    if stream:
        text = []
        with sdk.chat.completions.stream(
            model=settings.llm_model, messages=[{"role": "user", "content": question}]
        ) as events:
            for event in events:
                if event.type == "content.delta":
                    text.append(event.delta)
        return "".join(text), {}

    response = sdk.chat.completions.create(
        model=settings.llm_model,  # ignored: the store's own model provider wins
        messages=[{"role": "user", "content": question}],
    )
    usage = response.usage
    return response.choices[0].message.content or "", {
        "prompt_tokens": getattr(usage, "prompt_tokens", 0),
        "completion_tokens": getattr(usage, "completion_tokens", 0),
        "total_tokens": getattr(usage, "total_tokens", 0),
    }
