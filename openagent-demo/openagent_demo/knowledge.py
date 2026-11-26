"""Act 1 — the RAG knowledge base.

    POST /api/upload-file?store=<agent>   multipart; stored via the storage provider,
                                          recorded as a File row with status Pending
    POST /api/refresh-file-vectors        split → embed → one Vector row per chunk
    GET  /api/get-vectors?store=<agent>   inspect the chunks

Splitting is picked from the extension: `.md` always uses the Markdown splitter
(heading-aware), `.docx` named QA* uses the QA splitter, everything else uses the
store's splitProvider. PDFs and Office files are parsed server-side before splitting.
"""

from __future__ import annotations

from pathlib import Path

from .client import ApiError, OpenAgentClient, qualify, writable
from .config import Settings


def ingest(client: OpenAgentClient, settings: Settings, paths: list[Path]) -> list[dict]:
    """Upload each file into the agent's store and embed it. Returns per-file results.

    Idempotent: every upload gets a fresh random storage key, so a re-ingest of the same
    document would otherwise duplicate its chunks. Any earlier copy is dropped first —
    `delete-file` cascades to that file's vectors.
    """
    results = []
    for path in paths:
        if not path.is_file():
            results.append({"file": str(path), "status": "missing"})
            continue
        _drop_previous(client, settings, path.name)
        record = client.upload("upload-file", path, store=settings.agent, filename=path.name)
        row = {"file": path.name, "key": record.get("name", ""), "size": record.get("size", 0)}
        try:
            # Synchronous: returns once every chunk of this file is embedded.
            client.post("refresh-file-vectors", record)
            row["status"] = "embedded"
        except ApiError as exc:
            row["status"] = f"error: {exc}"
        results.append(row)
    return results


def _drop_previous(client: OpenAgentClient, settings: Settings, filename: str) -> None:
    for row in files(client, settings):
        if row.get("filename") == filename:
            try:
                client.post("delete-file", row)
            except ApiError:
                pass


def chunks(client: OpenAgentClient, settings: Settings) -> list[dict]:
    """Every vector in the agent's knowledge base."""
    vectors = client.get("get-vectors", store=settings.agent) or []
    return sorted(vectors, key=lambda v: (v.get("file", ""), v.get("index", 0)))


def files(client: OpenAgentClient, settings: Settings) -> list[dict]:
    """File rows for the agent's store, with their ingestion status and token cost."""
    return [f for f in (client.get("get-global-files") or []) if f.get("store") == settings.agent]


def reindex(client: OpenAgentClient, settings: Settings) -> bool:
    """Re-embed the whole store — what you call after switching embedding models.

    Note this walks the *storage provider root*, so on a shared local-filesystem
    provider it picks up every text file there, not only this store's uploads.
    Per-file `refresh-file-vectors` (used by `ingest`) is the precise option.
    """
    store = client.get("get-store", id=qualify(settings.agent)) or {}
    if not store:
        raise ApiError(f"agent {settings.agent} not found — run `provision` first")
    return bool(client.post("refresh-store-vectors", writable(store)))
