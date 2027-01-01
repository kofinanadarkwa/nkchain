"""ASGI request-boundary protections for the JSON API."""
import json
import logging
import os

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.rate_limit import enforce_ip_rate_limit
from app.core.security import hash_identifier
from app.database.connection import SessionLocal
from starlette.requests import Request
from starlette.concurrency import run_in_threadpool
from fastapi import HTTPException

class SecurityJSONFormatter(logging.Formatter):
    """Emit safe, machine-readable security events for log aggregation."""
    _FIELDS = ("reason", "path", "method", "status_code", "client_key")

    def format(self, record: logging.LogRecord) -> str:
        event = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for field in self._FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                event[field] = value
        return json.dumps(event, separators=(",", ":"))


logger = logging.getLogger("nkchain.security")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(SecurityJSONFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


class RequestBoundaryMiddleware:
    """Bounds request memory use, enforces JSON API contracts and global IP quotas."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.max_body_bytes = int(os.getenv("NKCHAIN_MAX_REQUEST_BYTES", "65536"))
        self.ip_limit = int(os.getenv("NKCHAIN_API_IP_LIMIT", "600"))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") == "/health":
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET").upper()
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                if int(content_length) > self.max_body_bytes:
                    await self._reject(send, 413, "Request body is too large")
                    logger.warning("security.request_rejected", extra={"reason": "body_too_large", "path": scope.get("path")})
                    return
            except ValueError:
                await self._reject(send, 400, "Invalid Content-Length")
                return

        # Compressed request bodies are unnecessary for this small JSON API and
        # complicate safe size accounting (decompression bombs).
        content_encoding = headers.get(b"content-encoding", b"identity").lower()
        if content_encoding not in {b"", b"identity"}:
            await self._reject(send, 415, "Compressed request bodies are not supported")
            return

        body = bytearray()
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] == "http.request":
                body.extend(message.get("body", b""))
                if len(body) > self.max_body_bytes:
                    await self._reject(send, 413, "Request body is too large")
                    logger.warning("security.request_rejected", extra={"reason": "body_too_large", "path": scope.get("path")})
                    return
                more_body = message.get("more_body", False)

        if body and method in {"POST", "PUT", "PATCH"}:
            content_type = headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
            if content_type != b"application/json":
                await self._reject(send, 415, "Content-Type must be application/json")
                logger.warning("security.request_rejected", extra={"reason": "unsupported_content_type", "path": scope.get("path")})
                return

        sent = False
        async def replay() -> Message:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        request = Request(scope, receive=replay)
        if scope.get("path", "").startswith("/"):
            first_segment = scope["path"].split("/", 2)[1] or "root"
            action = f"api:{method.lower()}:{first_segment}"
            session_factory = getattr(scope.get("app").state, "session_factory", SessionLocal)
            try:
                await run_in_threadpool(
                    self._check_ip_limit, session_factory, scope, action, self.ip_limit
                )
            except HTTPException as exc:
                logger.warning("security.rate_limit", extra={"path": scope.get("path"), "status_code": exc.status_code})
                await self._reject(send, exc.status_code, str(exc.detail), exc.headers)
                return

        async def replay_receive() -> Message:
            return await replay()

        client_host = request.client.host if request.client else "unknown-client"
        client_key = hash_identifier(client_host)[:16]
        async def observed_send(message: Message) -> None:
            if message["type"] == "http.response.start" and message.get("status") in {400, 401, 403, 413, 415, 422, 423, 429}:
                logger.warning(
                    "security.http_denied",
                    extra={"path": scope.get("path"), "method": method,
                           "status_code": message["status"], "client_key": client_key},
                )
            await send(message)

        await self.app(scope, replay_receive, observed_send)

    @staticmethod
    def _check_ip_limit(session_factory, scope: Scope, action: str, limit: int) -> None:
        """Run synchronous SQLAlchemy work off the event loop in its own session."""
        db = session_factory()
        try:
            enforce_ip_rate_limit(db, Request(scope), action, limit)
        finally:
            db.close()

    @staticmethod
    async def _reject(send: Send, status_code: int, detail: str, headers: dict | None = None) -> None:
        payload = json.dumps({"detail": detail}).encode("utf-8")
        response_headers = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
        for name, value in (headers or {}).items():
            response_headers.append((name.lower().encode(), str(value).encode()))
        await send({"type": "http.response.start", "status": status_code, "headers": response_headers})
        await send({"type": "http.response.body", "body": payload})
