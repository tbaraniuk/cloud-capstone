import httpx
import pytest
from conftest import ShardProcesses, free_port, wait_writable
from fastapi.testclient import TestClient

from capstone import coordinator
from capstone.ring import Ring

client = TestClient(coordinator.app)
shard_client = httpx.Client(trust_env=False)


@pytest.fixture(scope="module", autouse=True)
def coordinator_lifespan():
    with client:  # runs the lifespan, which opens the shared client to the shards
        yield


def replica_set(processes):
    return coordinator.Shard(leader=processes.urls[0], followers=processes.urls[1:], joined=True)


@pytest.fixture(scope="module")
def shard_processes(start_server, tmp_path_factory):
    """Two real shards of three replicas each: each process has its own rows."""
    sets = {}
    for name in ("a", "b"):
        sets[name] = ShardProcesses(start_server, tmp_path_factory.mktemp(name))
        wait_writable(sets[name].urls[0])
    return sets


@pytest.fixture(autouse=True)
def cluster(shard_processes, tmp_path, monkeypatch):
    """The leader addresses by shard name."""
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    monkeypatch.setattr(
        coordinator, "shards", {name: replica_set(p) for name, p in shard_processes.items()}
    )
    monkeypatch.setattr(coordinator, "ring", Ring(list(shard_processes)))
    monkeypatch.setattr(coordinator, "turns", {})
    coordinator.tables.clear()
    for table in (
        {"name": "users", "partition_key": "user_id"},
        {"name": "admins", "partition_key": "user_id"},
        {"name": "orders", "partition_key": "user_id", "sort_key": "created_at"},
    ):
        assert client.post("/create-table", json=table).status_code == 200
    yield {name: p.urls[0] for name, p in shard_processes.items()}
    # the shards live for the whole module, so empty them after each test
    for address in (p.urls[0] for p in shard_processes.values()):
        for line in shard_client.post(f"{address}/scan").iter_lines():
            shard_client.post(
                f"{address}/delete", content=line, headers={"content-type": "application/json"}
            )


def call(operation, table, data):
    field = "record" if operation == "create" else "key"
    return client.post(f"/{operation}", json={"table": table, field: data})


def holders(addresses, table, partition_key):
    body = {"table": table, "partition_key": partition_key, "sort_key": ""}
    return [
        a for a in addresses if shard_client.post(f"{a}/exists", json=body).json()["exists"]
    ]  # leaders


def test_record_is_stored_only_on_its_owner(cluster):
    used = set()
    for i in range(20):
        assert call("create", "users", {"user_id": str(i)}).status_code == 200
        owner = coordinator.ring.lookup("users", str(i))
        assert holders(cluster.values(), "users", str(i)) == [cluster[owner]]
        used.add(owner)
    assert used == set(cluster)


def test_create_read_replace_exists_delete():
    key = {"user_id": "42"}
    assert call("read", "users", key).status_code == 404
    assert call("exists", "users", key).json() == {"exists": False}
    assert call("delete", "users", key).status_code == 200

    for name in ("Ann", "Bob"):  # the second one replaces
        record = key | {"name": name}
        assert call("create", "users", record).status_code == 200
        assert call("read", "users", key).json() == {"record": record}
    assert call("exists", "users", key).json() == {"exists": True}

    assert call("delete", "users", key).status_code == 200
    assert call("read", "users", key).status_code == 404


def test_same_key_in_two_tables_and_two_sort_keys():
    assert call("create", "users", {"user_id": "1", "n": 1}).status_code == 200
    assert call("create", "admins", {"user_id": "1", "n": 2}).status_code == 200
    assert call("read", "users", {"user_id": "1"}).json()["record"]["n"] == 1
    assert call("read", "admins", {"user_id": "1"}).json()["record"]["n"] == 2

    for day in ("mon", "tue"):
        assert call("create", "orders", {"user_id": "1", "created_at": day}).status_code == 200
    for day in ("mon", "tue"):
        key = {"user_id": "1", "created_at": day}
        assert call("read", "orders", key).json() == {"record": key}


@pytest.mark.parametrize(
    "table, record",
    [
        ("users", {"name": "Ann"}),
        ("users", {"user_id": 42}),
        ("orders", {"user_id": "42"}),
        ("orders", {"user_id": "42", "created_at": None}),
    ],
)
def test_bad_key_is_400_and_nothing_is_stored(cluster, table, record):
    assert call("create", table, record).status_code == 400
    for address in cluster.values():
        assert shard_client.post(f"{address}/scan").text == ""


@pytest.mark.parametrize("operation", ["create", "read", "exists", "delete"])
def test_unknown_table_is_404(operation):
    assert call(operation, "nope", {"user_id": "1"}).status_code == 404


@pytest.mark.parametrize("operation", ["create", "read", "exists", "delete"])
def test_empty_ring_is_503(monkeypatch, operation):
    monkeypatch.setattr(coordinator, "ring", Ring([]))
    assert call(operation, "users", {"user_id": "1"}).status_code == 503


def test_unreachable_owner_is_503_and_no_other_shard_is_used(cluster, monkeypatch):
    dead = [f"http://127.0.0.1:{free_port()}" for _ in range(3)]
    monkeypatch.setitem(
        coordinator.shards,
        "dead",
        coordinator.Shard(leader=dead[0], followers=dead[1:], joined=True),
    )
    monkeypatch.setattr(coordinator, "ring", Ring(["a", "dead"]))
    user_id = next(
        str(i) for i in range(1000) if coordinator.ring.lookup("users", str(i)) == "dead"
    )
    assert call("create", "users", {"user_id": user_id}).status_code == 503
    assert call("read", "users", {"user_id": user_id}).status_code == 503
    assert holders(cluster.values(), "users", user_id) == []
