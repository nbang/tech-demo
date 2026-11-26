"""Thin client for OpenAgent's REST API.

Every OpenAgent endpoint returns the same envelope — {status, msg, data, data2} —
and is reached at /api/<verb-with-dashes>. Auth is a session cookie from
POST /api/signin (an accessToken or clientId/clientSecret Basic pair also works
when the instance is wired to Casdoor).

The one exception is /api/get-message-answer, which is Server-Sent Events: that is
where the agent loop reports itself (status, retrieved knowledge, tool calls, tokens).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

import httpx

from .config import OWNER, Settings


class ApiError(RuntimeError):
    """An OpenAgent response with status != "ok"."""


@dataclass
class Event:
    """One SSE frame from the agent loop."""

    name: str  # status | myinfo | myerror | vector | message | reason | tool-start | tool-delta | tool | search | chat | end
    data: str

    def json(self) -> Any:
        try:
            return json.loads(self.data)
        except json.JSONDecodeError:
            return None


def qualify(name: str, owner: str = OWNER) -> str:
    """OpenAgent's composite primary key is (owner, name), serialized as "owner/name"."""
    return name if "/" in name else f"{owner}/{name}"


# `get-store` decorates the row with a computed `fileTree` built from the store's files.
# Posting it back to `update-store` fails with "Not supported multiple primary keys", so
# any read-modify-write on a Store has to drop it first.
COMPUTED_STORE_FIELDS = ("fileTree",)


def writable(store: dict) -> dict:
    """A Store dict from `get-store`, safe to send back to `update-store`."""
    return {k: v for k, v in store.items() if k not in COMPUTED_STORE_FIELDS}


class OpenAgentClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base_url = settings.base_url
        # The signed-in account's organization. Not "admin": the built-in local login lives
        # in the "basic" org, and audit records are owned by the *user's* org, not by the
        # owner of the entities being touched.
        self.account_owner = OWNER
        self._http = httpx.Client(timeout=httpx.Timeout(settings.timeout, connect=10.0), follow_redirects=True)

    # --- plumbing -----------------------------------------------------------

    def _unwrap(self, response: httpx.Response) -> Any:
        response.raise_for_status()
        try:
            payload = response.json()
        except json.JSONDecodeError:
            raise ApiError(f"{response.request.url.path}: non-JSON response: {response.text[:200]}") from None
        if isinstance(payload, dict) and payload.get("status") == "error":
            raise ApiError(f"{response.request.url.path}: {payload.get('msg')}")
        return payload.get("data") if isinstance(payload, dict) else payload

    def get(self, path: str, **params: Any) -> Any:
        params = {k: v for k, v in params.items() if v is not None}
        return self._unwrap(self._http.get(f"{self.base_url}/api/{path}", params=params))

    def get2(self, path: str, **params: Any) -> tuple[Any, Any]:
        """Some list endpoints put the row count (or metadata) in `data2`."""
        params = {k: v for k, v in params.items() if v is not None}
        response = self._http.get(f"{self.base_url}/api/{path}", params=params)
        response.raise_for_status()
        payload = response.json()
        if payload.get("status") == "error":
            raise ApiError(f"{path}: {payload.get('msg')}")
        return payload.get("data"), payload.get("data2")

    def post(self, path: str, body: Any = None, **params: Any) -> Any:
        params = {k: v for k, v in params.items() if v is not None}
        return self._unwrap(
            self._http.post(f"{self.base_url}/api/{path}", params=params, json=body if body is not None else {})
        )

    def upload(self, path: str, file: Path, **params: Any) -> Any:
        with file.open("rb") as fh:
            return self._unwrap(
                self._http.post(
                    f"{self.base_url}/api/{path}",
                    params={k: v for k, v in params.items() if v is not None},
                    files={"file": (file.name, fh, "application/octet-stream")},
                )
            )

    def stream(self, path: str, **params: Any) -> Iterator[Event]:
        """Consume one SSE endpoint. Frames are `event: <name>` + one or more `data:` lines."""
        url = f"{self.base_url}/api/{path}"
        params = {k: v for k, v in params.items() if v is not None}
        with self._http.stream("GET", url, params=params, headers={"Accept": "text/event-stream"}) as response:
            response.raise_for_status()
            name, data = "", []  # type: str, list[str]
            for line in response.iter_lines():
                if line == "":  # blank line terminates a frame
                    if name:
                        yield Event(name, "\n".join(data))
                    name, data = "", []
                    continue
                if line.startswith("event:"):
                    name = line[len("event:") :].strip()
                elif line.startswith("data:"):
                    data.append(line[len("data:") :].lstrip(" "))
            if name:
                yield Event(name, "\n".join(data))

    def close(self) -> None:
        self._http.close()

    # --- auth ---------------------------------------------------------------

    def signin(self) -> dict:
        """Built-in username/password login. Keeps the session cookie on the client."""
        options = self.get("get-signin-options") or {}
        if not options.get("signinAvailable", True) and options.get("casdoorAvailable"):
            raise ApiError(
                "this instance delegates login to Casdoor; set an accessToken instead of user/password"
            )
        self.post("signin", {"username": self.settings.username, "password": self.settings.password})
        account = self.get("get-account")
        if not account:
            raise ApiError("signin succeeded but get-account returned nothing")
        self.account_owner = account.get("owner") or OWNER
        return account

    # --- generic upsert on the (owner, name) primary key ---------------------

    def upsert(self, entity: str, obj: dict) -> str:
        """add-<entity> if (owner, name) is free, otherwise update-<entity>.

        Returns "created" or "updated" so callers can report what happened.
        """
        name, owner = obj["name"], obj.get("owner", OWNER)
        existing = self.get(f"get-{entity}", id=qualify(name, owner))
        if existing:
            self.post(f"update-{entity}", obj, id=qualify(name, owner))
            return "updated"
        self.post(f"add-{entity}", obj)
        return "created"

    def delete(self, entity: str, name: str, owner: str = OWNER) -> bool:
        """delete-<entity>, tolerating an already-absent row."""
        try:
            self.post(f"delete-{entity}", {"owner": owner, "name": name})
            return True
        except (ApiError, httpx.HTTPStatusError):
            return False

    def health(self) -> dict:
        return self.get("health") or {}

    def version(self) -> dict:
        return self.get("get-version-info") or {}
