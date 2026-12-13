"""Structured logging: one JSON line per record, a closed set of events, a trace id per request."""

import contextvars
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import httpx

APP_LOGGER = "capstone"
TRACE_HEADER = "X-Trace-Id"


class Event(StrEnum):
    SHARD_REGISTERED = "shard_registered"
    SHARD_JOINED = "shard_joined"
    SHARD_LEFT = "shard_left"
    TABLE_CREATED = "table_created"
    REPORT_FAILED = "report_failed"
    JOIN_FAILED = "join_failed"
    FETCH_FAILED = "fetch_failed"
    CATCH_UP_FAILED = "catch_up_failed"
    CATCH_UP_STARTED = "catch_up_started"
    CATCH_UP_FINISHED = "catch_up_finished"
    SNAPSHOT_INSTALLED = "snapshot_installed"
    QUORUM_FAILED = "quorum_failed"
    FOLLOWER_EXPIRED = "follower_expired"
    REQUEST = "request"
    SERVER = "server"


# set while a request is handled; each asyncio task has its own value
trace_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("trace_id", default=None)


class JsonFormatter(logging.Formatter):
    """The app logs `logger.info(Event.X, extra={"details": {...}})`.

    A record of another logger (uvicorn, a library) has a text instead of an
    event and becomes `server`. A record of the app with a text is rejected.
    """

    def format(self, record: logging.LogRecord) -> str:
        details = dict(getattr(record, "details", {}))
        status = None
        if record.name == "uvicorn.access":
            # uvicorn: (client address, method, path, HTTP version, status code)
            assert isinstance(record.args, tuple)
            _, method, path, _, status = record.args
            event = Event.REQUEST
            details |= {"method": method, "path": path}
        elif isinstance(record.msg, Event):
            event = record.msg
        elif record.name.split(".")[0] == APP_LOGGER:
            raise ValueError(f"unknown event: {record.msg!r}")
        else:
            event = Event.SERVER
            details["message"] = record.getMessage()
        if record.exc_info:
            details["traceback"] = self.formatException(record.exc_info)
        line: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "event": event.value,
        }
        if status is not None:
            line["status"] = status
        if trace_id.get():
            line["trace_id"] = trace_id.get()
        line["details"] = details
        return json.dumps(line, default=str)


class TraceMiddleware:
    """Pure ASGI, not `BaseHTTPMiddleware`: that one runs the app in another task."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sent = dict(scope["headers"]).get(TRACE_HEADER.lower().encode(), b"").decode()
        # ponytail: a header that is not 32 hex characters is replaced, not rejected
        token = trace_id.set(sent if re.fullmatch(r"[0-9a-f]{32}", sent) else uuid.uuid4().hex)
        try:
            await self.app(scope, receive, send)
        finally:
            trace_id.reset(token)


async def _send_trace_id(request: httpx.Request) -> None:
    current = trace_id.get()
    if current:
        request.headers[TRACE_HEADER] = current


def traced_client(**kwargs) -> httpx.AsyncClient:
    """The one way to make an `httpx` client of the app: it passes the trace id on."""
    return httpx.AsyncClient(trust_env=False, event_hooks={"request": [_send_trace_id]}, **kwargs)
