"""Configuration, sourced from environment (OPENAGENT_* / OPENAI_* / EMBEDDING_*).

Everything the demo creates inside OpenAgent is named with the `demo-meridian-`
prefix, so `openagent-demo reset` can delete exactly what it made and nothing else.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Prefix for every entity this demo creates (providers, agent, MCP server, skill, policies).
PREFIX = "demo-meridian"

# OpenAgent's owner for system-created entities is always "admin" (see its CLAUDE.md).
OWNER = "admin"


@dataclass
class Settings:
    # --- The OpenAgent instance we drive -------------------------------------
    # A self-hosted single binary; the installer defaults to port 14000.
    base_url: str = os.getenv("OPENAGENT_URL", "http://localhost:14000").rstrip("/")
    # Built-in local login. A fresh instance ships admin/123.
    username: str = os.getenv("OPENAGENT_USER", "admin")
    password: str = os.getenv("OPENAGENT_PASSWORD", "123")

    # --- The model the agent thinks with (OpenAI-compatible endpoint) --------
    # Registered inside OpenAgent as a "Model" provider of type "OpenAI Compatible":
    # providerUrl = base url (with /v1), subType = model id, clientSecret = key.
    llm_base_url: str = os.getenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    llm_model: str = os.getenv("OPENAI_MODEL", "gemma4:31b")
    # Never empty: OpenAgent rejects a provider whose clientSecret is blank, even for
    # endpoints that ignore the key (Ollama, most vLLM deployments). Placeholder is fine.
    llm_api_key: str = os.getenv("OPENAI_API_KEY", "") or "no-key-needed"
    # Priced per 1k tokens so the usage/cost analytics act has real numbers to show.
    llm_input_price: float = float(os.getenv("OPENAI_INPUT_PRICE_PER_1K", "0.0002"))
    llm_output_price: float = float(os.getenv("OPENAI_OUTPUT_PRICE_PER_1K", "0.0006"))
    currency: str = os.getenv("OPENAGENT_CURRENCY", "USD")

    # --- The embedding model used for the knowledge base ---------------------
    # Registered as an "Embedding" provider of type "Ollama" (any OpenAI-compatible
    # /v1 embeddings endpoint works — Ollama serves one).
    embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", "http://localhost:11434/v1")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "nomic-embed-text")
    # Same rule, and it bites harder here: a blank embedding clientSecret makes the turn
    # report "No embedding model configured" and answer with no knowledge base at all.
    embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "") or "no-key-needed"
    embedding_price: float = float(os.getenv("EMBEDDING_PRICE_PER_1K", "0.00002"))

    # --- The bundled MCP server (act 4) -------------------------------------
    # Serves Meridian's private shipment data over MCP StreamableHTTP.
    mcp_host: str = os.getenv("MCP_HOST", "127.0.0.1")
    mcp_port: int = int(os.getenv("MCP_PORT", "14099"))
    mcp_url: str = os.getenv("MCP_URL", "")

    # --- Behaviour ----------------------------------------------------------
    # HTTP read timeout for one agent turn (tool loops can run for a while).
    timeout: float = float(os.getenv("OPENAGENT_TIMEOUT", "300"))
    # How many knowledge chunks the agent retrieves per question.
    knowledge_count: int = int(os.getenv("OPENAGENT_KNOWLEDGE_COUNT", "6"))
    # Where run artefacts (chat ids, the store's API key) are cached between commands.
    state_dir: Path = Path(os.getenv("OPENAGENT_STATE_DIR", ".openagent-demo"))
    examples_dir: Path = Path(os.getenv("OPENAGENT_EXAMPLES_DIR", "examples"))

    def __post_init__(self) -> None:
        self.state_dir = Path(self.state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.examples_dir = Path(self.examples_dir)
        if not self.mcp_url:
            self.mcp_url = f"http://{self.mcp_host}:{self.mcp_port}/mcp"

    # Names of the entities the demo owns, all derived from PREFIX.
    @property
    def model_provider(self) -> str:
        return f"{PREFIX}-model"

    @property
    def embedding_provider(self) -> str:
        return f"{PREFIX}-embedding"

    @property
    def agent(self) -> str:
        """The Store name. In OpenAgent a Store *is* the agent: model + embeddings +
        knowledge + tools + skills + MCP server + prompt, addressable at /agents/."""
        return f"{PREFIX}-desk"

    @property
    def mcp_server(self) -> str:
        return f"{PREFIX}-mcp"

    @property
    def skill(self) -> str:
        return f"{PREFIX}-postmortem"


settings = Settings()
