import shutil

import httpx
import pytest
from conftest import ShardProcesses, free_port
from fastapi.testclient import TestClient
from test_replication import wait_for

from capstone import coordinator, shard


def get(url, path):
    return httpx.get(url + path, trust_env=False, timeout=5)


@pytest.mark.parametrize("app", [coordinator.app, shard.app])
def test_version(app, monkeypatch):
    client = TestClient(app)
    monkeypatch.setenv("BUILD_VERSION", "abc123")
    assert client.get("/version").json() == {"version": "abc123"}
    monkeypatch.delenv("BUILD_VERSION")
    assert client.get("/version").json() == {"version": "unknown"}
    assert client.get("/health").json() == {"status": "ok"}


def test_coordinator_ready(monkeypatch):
    client = TestClient(coordinator.app)
    monkeypatch.setattr(coordinator, "shards", {})
    assert client.get("/ready").status_code == 503
    monkeypatch.setattr(
        coordinator,
        "shards",
        {"s": coordinator.Shard(leader="http://l", followers=[], joined=False)},
    )
    assert client.get("/ready").status_code == 503  # reported, not in the ring
    monkeypatch.setattr(
        coordinator,
        "shards",
        {"s": coordinator.Shard(leader="http://l", followers=[], joined=True)},
    )
    assert client.get("/ready").json() == {"ready": True}


def test_follower_ready_after_catching_up(start_server, tmp_path):
    replicas = ShardProcesses(start_server, tmp_path)
    _, follower, _ = replicas.urls
    wait_for(lambda: get(follower, "/ready").status_code == 200)

    replicas.stop(0)  # the follower can not catch up from an empty disk
    replicas.stop(1)
    shutil.rmtree(tmp_path / "1")
    replicas.restart(1)
    assert get(follower, "/ready").status_code == 503
    assert get(follower, "/health").status_code == 200

    replicas.restart(0)
    wait_for(lambda: get(follower, "/ready").status_code == 200)


def test_leader_not_ready_while_catching_up(start_server, tmp_path):
    replicas = ShardProcesses(start_server, tmp_path)
    leader = replicas.urls[0]
    wait_for(lambda: get(leader, "/ready").status_code == 200)

    replicas.stop(0)
    replicas.stop(1)
    replicas.stop(2)
    shutil.rmtree(tmp_path / "0")  # an empty disk and no followers to catch up from
    replicas.restart(0)
    assert get(leader, "/ready").status_code == 503


def test_leader_ready_after_join(start_server, tmp_path):
    port = free_port()
    coordinator_url = f"http://127.0.0.1:{port}"
    env = {"TABLES_FILE": str(tmp_path / "t.json"), "SHARDS_FILE": str(tmp_path / "s.json")}
    replicas = ShardProcesses(start_server, tmp_path, coordinator_url=coordinator_url)
    leader = replicas.urls[0]
    assert get(leader, "/ready").status_code == 503  # the coordinator is not there yet

    start_server("coordinator", port, env)
    wait_for(lambda: get(leader, "/ready").status_code == 200, seconds=15)
    assert get(coordinator_url, "/ready").status_code == 200
