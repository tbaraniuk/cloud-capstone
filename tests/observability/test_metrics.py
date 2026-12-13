import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from capstone import coordinator, shard
from capstone.observability import metrics
from capstone.replication.followers import Followers


def lines(capsys):
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]


def test_emf_line_is_valid(capsys):
    metrics.emit(
        {"role": "leader", "shard": "a"}, {"Rows": (12, "Count"), "Latency": (3.5, "Milliseconds")}
    )
    (line,) = lines(capsys)
    (directive,) = line["_aws"]["CloudWatchMetrics"]
    assert isinstance(line["_aws"]["Timestamp"], int)
    assert directive["Namespace"] == "Capstone"
    assert directive["Dimensions"] == [["role", "shard"]]
    assert directive["Metrics"] == [
        {"Name": "Rows", "Unit": "Count"},
        {"Name": "Latency", "Unit": "Milliseconds"},
    ]
    # every name of the directive is a member of the root
    for name in [*directive["Dimensions"][0], *(m["Name"] for m in directive["Metrics"])]:
        assert name in line
    assert line["Rows"] == 12 and line["role"] == "leader"


@pytest.fixture
def app():
    app = FastAPI()
    app.add_middleware(
        metrics.RequestMetrics,
        operations={"ok", "missing", "busy", "boom"},
        dimensions={"role": "test"},
    )

    @app.post("/ok")
    async def ok():
        return {}

    @app.post("/missing")
    async def missing():
        raise HTTPException(404)

    @app.post("/busy")
    async def busy():
        raise HTTPException(503)

    @app.post("/boom")
    async def boom():
        raise RuntimeError("bug")

    @app.post("/fetch")
    async def fetch():
        return {}

    @app.get("/health")
    async def health():
        return {}

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    "path, status, errors",
    [("ok", 200, 0), ("missing", 404, 0), ("busy", 503, 1), ("boom", 500, 1)],
)
def test_request_line(app, capsys, path, status, errors):
    assert app.post("/" + path).status_code == status
    (line,) = lines(capsys)
    assert line["role"] == "test" and "operation" not in line
    assert (line["Requests"], line["Errors"]) == (1, errors)
    assert line["Latency"] >= 0


def test_exception_is_raised_again(app, capsys):
    with pytest.raises(RuntimeError):
        TestClient(app.app).post("/boom")  # a client that raises server exceptions
    assert lines(capsys)[0]["Errors"] == 1


def test_other_paths_are_not_measured(app, capsys):
    app.post("/fetch")
    app.get("/health")
    app.post("/unknown")
    assert lines(capsys) == []


def test_coordinator_measures_a_record_operation(capsys):
    coordinator_client = TestClient(coordinator.app)
    # an unknown table is a 404, which is not an error of the store
    assert (
        coordinator_client.post("/read", json={"table": "nope", "key": {"id": "1"}}).status_code
        == 404
    )
    (line,) = [l for l in lines(capsys) if "Requests" in l]
    assert (line["role"], line["shard"], line["Errors"]) == ("coordinator", "-", 0)


def test_shard_measures_a_record_operation(capsys):
    key = {"table": "users", "partition_key": "u1", "sort_key": ""}
    assert TestClient(shard.app).post("/get", json=key).status_code == 200
    (line,) = [l for l in lines(capsys) if "Requests" in l]
    assert (line["role"], line["shard"]) == ("standalone", "-")


def test_periodic_line_of_an_idle_node(capsys, monkeypatch):
    monkeypatch.setattr(metrics, "INTERVAL", 0.05)

    async def run():
        task = asyncio.create_task(
            metrics.periodic({"role": "coordinator", "shard": "-"}, lambda: {"Rows": (7, "Count")})
        )
        await asyncio.sleep(0.2)
        task.cancel()

    asyncio.run(run())
    beats = lines(capsys)
    assert len(beats) >= 3  # about one every 0.05 s, with no request at all
    assert all(b["Heartbeat"] == 1 and b["Rows"] == 7 for b in beats)


def test_rows(monkeypatch):
    monkeypatch.setattr(shard, "ROLE", "follower")
    monkeypatch.setattr(shard, "rows", {("t", str(i), ""): {} for i in range(12)})
    assert shard.metric_values() == {"Rows": (12, "Count")}


def leader_with_followers(monkeypatch, offsets):
    members = Followers(10)
    for address, offset in offsets.items():
        members.request(address, offset)
    monkeypatch.setattr(shard, "ROLE", "leader")
    monkeypatch.setattr(shard, "journal", SimpleNamespace(last=20))
    monkeypatch.setattr(shard, "followers", members)
    monkeypatch.setattr(shard, "rows", {})


def test_lag_is_the_greater_of_the_followers(monkeypatch):
    leader_with_followers(monkeypatch, {"f1": 19, "f2": 14})
    assert shard.metric_values()["ReplicationLag"] == (6, "Count")
    leader_with_followers(monkeypatch, {"f1": 17})
    assert shard.metric_values()["ReplicationLag"] == (3, "Count")


def test_no_lag_without_a_known_follower(monkeypatch):
    leader_with_followers(monkeypatch, {})
    assert "ReplicationLag" not in shard.metric_values()


def test_quorum_failure_line(capsys):
    shard.quorum_failed(5)
    (line,) = [l for l in lines(capsys) if "QuorumFailures" in l]
    assert line["QuorumFailures"] == 1


def test_replica_without_a_name_does_not_start(monkeypatch):
    monkeypatch.setattr(shard, "ROLE", "follower")
    monkeypatch.delenv("SHARD_NAME", raising=False)
    with pytest.raises(RuntimeError, match="SHARD_NAME"), TestClient(shard.app):
        pass
