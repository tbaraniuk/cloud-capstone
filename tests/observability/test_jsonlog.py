import asyncio
import io
import json
import logging
import os
import subprocess
import sys
import time
import types
import uuid
from pathlib import Path

import httpx
import pytest
from conftest import free_port
from fastapi import FastAPI

from capstone import coordinator, shard
from capstone.observability.jsonlog import (
    Event,
    JsonFormatter,
    TraceMiddleware,
    trace_id,
    traced_client,
)
from capstone.replication.followers import Followers

ROOT = Path(__file__).parents[2]
TOP = ["timestamp", "level", "event", "details"]


@pytest.fixture
def lines():
    """Lines that the app logger writes, as dicts. The app logger is the one the code uses."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    app_logger = logging.getLogger("capstone")
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.DEBUG)
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    app_logger.removeHandler(handler)
    app_logger.setLevel(logging.NOTSET)


# 1.1 formatter


def test_fixed_fields_and_utc_timestamp(lines):
    logging.getLogger("capstone").warning(Event.FOLLOWER_EXPIRED)
    [line] = lines()
    assert list(line) == TOP
    assert (
        line["level"] == "WARNING" and line["event"] == "follower_expired" and line["details"] == {}
    )
    assert line["timestamp"].endswith("+00:00")


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
def test_levels(lines, level):
    logging.getLogger("capstone").log(getattr(logging, level), Event.SERVER)
    assert lines()[0]["level"] == level


def test_traceback_is_one_line_inside_details(lines):
    try:
        _ = 1 / 0
    except ZeroDivisionError:
        logging.getLogger("capstone").exception(Event.FETCH_FAILED)
    [line] = lines()
    assert (
        "ZeroDivisionError" in line["details"]["traceback"] and "\n" in line["details"]["traceback"]
    )


def test_extra_fields_stay_in_details(lines):
    logging.getLogger("capstone").info(
        Event.SHARD_JOINED, extra={"details": {"shard": "a", "offset": 3}}
    )
    [line] = lines()
    assert line["details"] == {"shard": "a", "offset": 3}
    assert "shard" not in line and "offset" not in line


def test_unknown_event_is_rejected():
    record = logging.LogRecord("capstone", logging.INFO, "", 0, "no_such_event", None, None)
    with pytest.raises(ValueError):
        JsonFormatter().format(record)


def test_record_without_event_becomes_server():
    record = logging.LogRecord(
        "uvicorn.error", logging.INFO, "", 0, "Application startup complete.", None, None
    )
    line = json.loads(JsonFormatter().format(record))
    assert line["event"] == "server" and line["details"] == {
        "message": "Application startup complete."
    }
    assert "status" not in line and "trace_id" not in line


# 1.2 failed calls


def test_failed_fetch_writes_one_error_line(lines, monkeypatch):
    monkeypatch.setattr(shard, "journal", types.SimpleNamespace(last=0))

    async def run():
        with pytest.raises(TimeoutError):  # follow() retries for ever
            await asyncio.wait_for(shard.follow("http://127.0.0.1:1", "me"), 0.5)

    asyncio.run(run())
    [line] = lines()
    assert line["event"] == "fetch_failed" and line["level"] == "ERROR"
    assert "ConnectError" in line["details"]["error"]


# 1.3 new events


def test_coordinator_events(lines, tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    monkeypatch.setattr(coordinator, "SHARDS_FILE", tmp_path / "shards.json")
    monkeypatch.setattr(coordinator, "tables", {})
    monkeypatch.setattr(coordinator, "shards", {})
    monkeypatch.setattr(coordinator, "ring", coordinator.Ring([]))
    monkeypatch.setattr(
        coordinator, "shard_client", httpx.AsyncClient(timeout=5), raising=False
    )  # set by the lifespan

    async def run():
        await coordinator.create_table(coordinator.CreateTableRequest(name="t", partition_key="id"))
        await coordinator.register_shard(
            coordinator.RegisterShardRequest(name="s", leader="http://l", followers=[])
        )
        await coordinator.join_shard(coordinator.JoinShardRequest(name="s"))
        await asyncio.gather(*coordinator.join_tasks.values())  # the background task

    asyncio.run(run())
    assert [(l["event"], l["level"]) for l in lines()] == [
        ("table_created", "INFO"),
        ("shard_registered", "INFO"),
        ("shard_joined", "INFO"),
    ]


def test_catch_up_events(lines, monkeypatch):
    async def pull(*args):
        pass

    monkeypatch.setattr(shard, "journal", types.SimpleNamespace(last=7))
    monkeypatch.setattr(shard, "pull", pull)
    monkeypatch.setattr(shard, "followers", Followers(10))
    shard.followers.request("a", 1)
    shard.followers.request("b", 2)
    monkeypatch.setattr(shard, "catching_up", True)
    asyncio.run(shard.catch_up())
    assert [(l["event"], l["level"]) for l in lines()] == [
        ("catch_up_started", "INFO"),
        ("catch_up_finished", "INFO"),
    ]


def test_snapshot_installed_event(lines, monkeypatch):
    class Client:
        async def post(self, url):
            return httpx.Response(
                200, json={"offset": 4, "rows": []}, request=httpx.Request("POST", url)
            )

    monkeypatch.setattr(shard, "journal", types.SimpleNamespace(install=lambda *a: None))
    monkeypatch.setattr(shard, "marker", None)
    asyncio.run(shard.install_snapshot(Client(), "http://leader"))
    [line] = lines()
    assert (line["event"], line["level"], line["details"]) == (
        "snapshot_installed",
        "INFO",
        {"offset": 4},
    )


def test_follower_expired_event(lines, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(shard, "followers", Followers(1, lambda: now[0]))
    shard.followers.request("f1", 0)
    now[0] = 5

    async def run():
        with pytest.raises(TimeoutError):  # expire_followers() runs for ever
            await asyncio.wait_for(shard.expire_followers(), 1.5)

    asyncio.run(run())
    [line] = lines()
    assert (line["event"], line["level"], line["details"]) == (
        "follower_expired",
        "WARNING",
        {"follower": "f1"},
    )


# 2 trace, in one process


def traced_app():
    app = FastAPI()
    app.add_middleware(TraceMiddleware)

    @app.get("/slow/{n}")
    async def slow(n: int):
        await asyncio.sleep(0.2 if n == 0 else 0.05)  # the second request finishes first
        logging.getLogger("capstone").info(Event.SERVER)
        return {"trace_id": trace_id.get()}

    return app


def test_trace_id_with_and_without_request(lines):
    logging.getLogger("capstone").info(Event.SERVER)
    asyncio.run(
        httpx.AsyncClient(transport=httpx.ASGITransport(traced_app()), base_url="http://t").get(
            "/slow/1"
        )
    )
    outside, inside = lines()
    assert "trace_id" not in outside
    assert len(inside["trace_id"]) == 32 and int(inside["trace_id"], 16) >= 0


def test_concurrent_requests_keep_their_trace_id(lines):
    ids = [uuid.uuid4().hex, uuid.uuid4().hex]

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(traced_app()), base_url="http://t"
        ) as c:
            return await asyncio.gather(
                *(c.get(f"/slow/{i}", headers={"X-Trace-Id": ids[i]}) for i in range(2))
            )

    answers = asyncio.run(run())
    assert [a.json()["trace_id"] for a in answers] == ids
    assert sorted(l["trace_id"] for l in lines()) == sorted(ids)  # two lines, one per request


def test_client_sends_the_trace_id():
    seen = []

    def handler(request):
        seen.append(request.headers.get("X-Trace-Id"))
        return httpx.Response(200)

    async def run():
        async with traced_client(transport=httpx.MockTransport(handler)) as client:
            await client.get("http://x/")  # outside a request: no header
            token = trace_id.set("a" * 32)
            await client.get("http://x/")
            trace_id.reset(token)

    asyncio.run(run())
    assert seen == [None, "a" * 32]


# 2 and 3, 4.1: real uvicorn processes with --log-config


class Server:
    def __init__(self, name, tmp_path, **env):
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.out = (tmp_path / f"{name}.log").open("w+")
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                f"capstone.{name}:app",
                "--port",
                str(self.port),
                "--log-config",
                str(ROOT / "log_config.json"),
            ],
            env=os.environ | env,
            stdout=self.out,
            stderr=subprocess.STDOUT,
        )
        for _ in range(100):
            if '"Application startup complete' in self.read():
                return
            time.sleep(0.1)
        pytest.fail(f"{name} did not start:\n{self.read()}")

    def read(self):
        self.out.seek(0)
        return self.out.read()

    def lines(self, path=None, timeout=3):
        """Parsed lines; with a path, wait for the request line of that path."""
        deadline = time.monotonic() + timeout
        while True:
            # every line must be JSON; the metric lines (EMF) are not log lines
            found = [
                line for line in map(json.loads, self.read().splitlines()) if "_aws" not in line
            ]
            if (
                path is None
                or any(l["details"].get("path") == path for l in found)
                or time.monotonic() > deadline
            ):
                return found
            time.sleep(0.05)

    def stop(self):
        self.process.terminate()
        self.process.wait()


@pytest.fixture
def servers(tmp_path):
    started = []

    def start(name, **env):
        started.append(Server(name, tmp_path, **env))
        return started[-1]

    yield start
    for server in started:
        server.stop()


def test_trace_id_crosses_coordinator_and_shard(servers, tmp_path):
    coordinator_server = servers(
        "coordinator", TABLES_FILE=str(tmp_path / "t.json"), SHARDS_FILE=str(tmp_path / "s.json")
    )
    shard_server = servers("shard")
    c = coordinator_server.url
    post = lambda path, body, **kw: httpx.post(c + path, json=body, trust_env=False, **kw)
    assert post("/create-table", {"name": "t", "partition_key": "id"}).status_code == 200
    assert (
        post(
            "/register-shard", {"name": "s", "leader": shard_server.url, "followers": []}
        ).status_code
        == 200
    )
    assert post("/join-shard", {"name": "s"}).status_code == 200
    while httpx.get(f"{c}/join-status/s", trust_env=False).json()["state"] != "done":
        time.sleep(0.05)
    trace = uuid.uuid4().hex
    assert (
        post(
            "/create", {"table": "t", "record": {"id": "1"}}, headers={"X-Trace-Id": trace}
        ).status_code
        == 200
    )

    def request_line(server, path):
        return [
            l
            for l in server.lines(path)
            if l["event"] == "request" and l["details"]["path"] == path
        ][-1]

    assert request_line(coordinator_server, "/create")["trace_id"] == trace
    assert request_line(shard_server, "/put")["trace_id"] == trace


def test_all_lines_are_json_and_status_does_not_set_level(servers, tmp_path):
    server = servers(
        "coordinator", TABLES_FILE=str(tmp_path / "t.json"), SHARDS_FILE=str(tmp_path / "s.json")
    )
    post = lambda path, body: httpx.post(server.url + path, json=body, trust_env=False).status_code
    assert post("/create-table", {"name": "t", "partition_key": "id"}) == 200
    assert post("/read", {"table": "nope", "key": {}}) == 404
    assert post("/create", {"table": "t", "record": {"id": "1"}}) == 503  # no shard
    found = server.lines("/create")  # every line parsed with json.loads, start-up lines included
    assert found[0]["event"] == "server" and "trace_id" not in found[0]
    statuses = {l["details"]["path"]: l for l in found if l["event"] == "request"}
    assert [statuses[p]["status"] for p in ("/create-table", "/read", "/create")] == [200, 404, 503]
    assert {l["level"] for l in statuses.values()} == {"INFO"}
    assert all("trace_id" in l for l in statuses.values())
    assert any(l["event"] == "table_created" and "trace_id" in l for l in found)
