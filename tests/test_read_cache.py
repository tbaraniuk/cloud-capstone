import pytest
from conftest import ShardProcesses, wait_writable
from fastapi.testclient import TestClient

from capstone import cache as cache_module
from capstone import coordinator
from capstone.ring import Ring

client = TestClient(coordinator.app)
KEY = {"table": "users", "key": {"id": "1"}}


@pytest.fixture(scope="module", autouse=True)
def coordinator_lifespan():
    with client:
        yield


@pytest.fixture
def cached(start_server, tmp_path, monkeypatch):
    """One real shard, the cache on, and a list of the calls the coordinator sends to replicas."""
    processes = ShardProcesses(start_server, tmp_path)
    wait_writable(processes.urls[0])
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    monkeypatch.setattr(coordinator, "tables", {})
    monkeypatch.setattr(coordinator, "turns", {})
    shard = coordinator.Shard(leader=processes.urls[0], followers=processes.urls[1:], joined=True)
    monkeypatch.setattr(coordinator, "shards", {"a": shard})
    monkeypatch.setattr(coordinator, "ring", Ring(["a"]))
    monkeypatch.setattr(coordinator, "cache", cache_module.ReadCache(10, 3))
    table = {"name": "users", "partition_key": "id"}
    assert client.post("/create-table", json=table).status_code == 200
    calls, ask = [], coordinator.ask

    async def counting_ask(address, path, body):
        calls.append(path)
        return await ask(address, path, body)

    monkeypatch.setattr(coordinator, "ask", counting_ask)
    return calls


def create(value, key="1"):
    return client.post("/create", json={"table": "users", "record": {"id": key, "v": value}})


def read(key="1"):
    return client.post("/read", json={"table": "users", "key": {"id": key}})


def test_second_read_calls_no_shard(cached):
    create("A")
    assert read().json() == {"record": {"id": "1", "v": "A"}}
    calls = len(cached)
    assert calls == 2
    assert read().json() == {"record": {"id": "1", "v": "A"}}
    assert len(cached) == calls


def test_exists_after_read_calls_no_shard(cached):
    create("A")
    read()
    calls = len(cached)
    assert client.post("/exists", json=KEY).json() == {"exists": True}
    assert len(cached) == calls


def test_not_found_is_cached(cached):
    assert read().status_code == 404
    calls = len(cached)
    assert read().status_code == 404
    assert client.post("/exists", json=KEY).json() == {"exists": False}
    assert len(cached) == calls


def test_failure_is_not_cached(cached):
    create("A")
    original = coordinator.ask

    async def nobody(address, path, body):
        return None

    coordinator.ask = nobody
    try:
        assert read().status_code == 503
    finally:
        coordinator.ask = original
    assert read().status_code == 200


def test_read_after_create(cached):
    create("A")
    read()
    create("B")
    assert read().json() == {"record": {"id": "1", "v": "B"}}


def test_read_after_delete(cached):
    create("A")
    read()
    assert client.post("/delete", json=KEY).status_code == 200
    assert read().status_code == 404


def test_create_after_cached_not_found(cached):
    assert read().status_code == 404
    create("A")
    assert read().status_code == 200


def test_entry_past_ttl_reads_shards(cached, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(cache_module.time, "monotonic", lambda: now[0])
    create("A")
    read()
    calls = len(cached)
    now[0] = 110.0
    read()
    assert len(cached) == calls + 2


def test_cache_off(cached, monkeypatch):
    monkeypatch.setattr(coordinator.cache, "ttl", 0)
    create("A")
    read()
    calls = len(cached)
    read()
    assert len(cached) == calls + 2


def test_metrics(cached, capsys):
    create("A")
    capsys.readouterr()
    read()
    assert '"CacheMisses": 1' in capsys.readouterr().out
    read()
    assert '"CacheHits": 1' in capsys.readouterr().out


def test_no_cache_metric_when_off(cached, monkeypatch, capsys):
    monkeypatch.setattr(coordinator.cache, "ttl", 0)
    create("A")
    read()
    out = capsys.readouterr().out
    assert "CacheHits" not in out and "CacheMisses" not in out
