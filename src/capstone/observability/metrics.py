"""Metrics as EMF (Embedded Metric Format) lines on stdout (ADR-0012).

CloudWatch reads such a line from the logs and makes metrics of it. A metric
line is not a log record: it does not go through the logger.
"""

import asyncio
import json
import os
import time
from collections.abc import Callable

NAMESPACE = "Capstone"
INTERVAL = float(os.environ.get("METRICS_INTERVAL", "10"))  # seconds between periodic lines


def emit(dimensions: dict[str, str], metrics: dict[str, tuple[float, str]]) -> None:
    """Write one EMF line. `metrics` is {name: (value, unit)}."""
    line = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": NAMESPACE,
                    "Dimensions": [list(dimensions)],
                    "Metrics": [
                        {"Name": name, "Unit": unit} for name, (_, unit) in metrics.items()
                    ],
                }
            ],
        },
        **dimensions,
        **{name: value for name, (value, _) in metrics.items()},
    }
    print(json.dumps(line), flush=True)


class RequestMetrics:
    """Pure ASGI, like `TraceMiddleware`: one line per request of an operation in `operations`.

    Other paths (`/fetch` is held on purpose, probes, internal calls) are not measured.
    An unhandled exception counts as status 500 and is raised again.
    """

    def __init__(self, app, operations: set[str], dimensions: dict[str, str]):
        self.app = app
        self.operations = operations
        self.dimensions = dimensions

    async def __call__(self, scope, receive, send):
        operation = scope.get("path", "").lstrip("/") if scope["type"] == "http" else None
        if operation not in self.operations:
            await self.app(scope, receive, send)
            return
        status = 500  # stays if the app raises before it answers
        started = time.perf_counter()

        async def send_and_note(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_and_note)
        finally:
            emit(
                self.dimensions,
                {
                    "Requests": (1, "Count"),
                    "Errors": (int(status >= 500), "Count"),
                    "Latency": ((time.perf_counter() - started) * 1000, "Milliseconds"),
                },
            )


async def periodic(
    dimensions: dict[str, str], extra: Callable[[], dict[str, tuple[float, str]]] = dict
) -> None:
    """Every INTERVAL seconds: `Heartbeat`, whether or not the node gets requests, and `extra()`."""
    while True:
        emit(dimensions, {"Heartbeat": (1, "Count")} | extra())
        await asyncio.sleep(INTERVAL)
