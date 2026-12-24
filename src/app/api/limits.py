"""Request size and rate limits for ``/api``.

Counters live in this process, which matches the single-instance deployment. They reset on
restart and would not be shared between several instances.
"""

from __future__ import annotations

import time
from collections import Counter

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import problem
from app.config.settings import get_settings

_UPLOAD_PATH = "/api/competitors/upload"
_LOGIN_PATH = "/api/auth/login"
_JSON_BODY_LIMIT = 64 * 1024  # also the allowance for multipart framing around an upload
_WINDOW_SECONDS = 60


def client_address(scope: Scope, trusted_hops: int, header: str = "") -> str:
    """The caller's address: from ``header`` if the host sets one, otherwise the
    X-Forwarded-For entry our own outermost proxy added.

    Entries further left were supplied by the client and can be anything.
    """
    if header:
        name = header.lower().encode("latin-1")
        value = next((v for k, v in scope["headers"] if k == name), b"").decode("latin-1").strip()
        if value:
            return value
    if trusted_hops > 0:
        values = [v.decode("latin-1") for k, v in scope["headers"] if k == b"x-forwarded-for"]
        chain = [part.strip() for part in ",".join(values).split(",") if part.strip()]
        if chain:
            return chain[-min(trusted_hops, len(chain))]
    client = scope.get("client")
    return client[0] if client else "unknown"


class ApiLimits:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._window = 0
        self._hits: Counter[tuple[str, str]] = Counter()

    def _over_limit(self, scope: Scope) -> bool:
        settings = get_settings()
        if scope["path"] == _LOGIN_PATH:
            kind, limit = "login", settings.rate_limit_logins
        elif scope["method"] in ("GET", "HEAD", "OPTIONS"):
            kind, limit = "read", settings.rate_limit_reads
        else:
            kind, limit = "write", settings.rate_limit_writes
        window = int(time.monotonic() // _WINDOW_SECONDS)
        if window != self._window:  # also bounds memory: one minute of addresses at most
            self._window = window
            self._hits.clear()
        key = (kind, client_address(scope, settings.trusted_proxy_hops, settings.client_ip_header))
        self._hits[key] += 1
        return self._hits[key] > limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/") or path == "/api/health":
            await self.app(scope, receive, send)
            return

        if self._over_limit(scope):
            response = problem(429, "Too many requests", "Wait a minute and try again.")
            response.headers["Retry-After"] = str(_WINDOW_SECONDS)
            await response(scope, receive, send)
            return

        limit = _JSON_BODY_LIMIT
        if path == _UPLOAD_PATH:
            limit += get_settings().max_upload_bytes
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            response = problem(413, "Request too large", f"The limit is {limit:,} bytes.")
            await response(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            # A chunked request declares no length, so count what actually arrives.
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=413, detail=f"The limit is {limit:,} bytes.")
            return message

        await self.app(scope, limited_receive, send)
