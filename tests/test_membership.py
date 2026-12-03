import asyncio
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from capstone import coordinator
from capstone.ring import Ring
from conftest import free_port

client = TestClient(coordinator.app)


@pytest.fixture(autouse=True)
def empty_coordinator(tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    monkeypatch.setattr(coordinator, "SHARDS_FILE", tmp_path / "shards.json")
    monkeypatch.setattr(coordinator, "tables", {})
    monkeypatch.setattr(coordinator, "shards", [])
    monkeypatch.setattr(coordinator, "ring", Ring([]))
    monkeypatch.setattr(coordinator, "lock", coordinator.RWLock())
    assert client.post("/create-table", json={"name": "users", "partition_key": "id"}).status_code == 200


@pytest.fixture
def new_shard(start_server):
    def start(port=None):
        port = port or free_port()
        start_server("shard", port)
        return f"http://127.0.0.1:{port}"

    return start


def register(address):
    return client.post("/register-shard", json={"address": address}).status_code


def create(record):
    assert client.post("/create", json={"table": "users", "record": record}).status_code == 200


def read(key):
    return client.post("/read", json={"table": "users", "key": {"id": key}})


def rows_of(shard_client, address):
    # split on "\n" only, a record may contain U+2028
    lines = shard_client.post(f"{address}/scan").text.split("\n")[:-1]
    return {row["partition_key"]: row["record"] for row in map(json.loads, lines)}


KEYS = [str(i) for i in range(60)]


def records():
    return {key: {"id": key, "text": "a b"} for key in KEYS}


def assert_each_row_on_its_owner(shard_client, addresses, expected):
    ring = Ring(addresses)
    for address in addresses:
        owned = {k: v for k, v in expected.items() if ring.lookup("users", k) == address}
        assert rows_of(shard_client, address) == owned


def test_empty_address_is_400():
    assert register("") == 400
    assert coordinator.shards == []


def test_join_moves_rows_and_registering_again_changes_nothing(new_shard, shard_client):
    first, second = new_shard(), new_shard()
    assert register(first) == 200
    for record in records().values():
        create(record)
    assert register(second) == 200
    assert 0 < len(rows_of(shard_client, second)) < len(KEYS)
    assert_each_row_on_its_owner(shard_client, [first, second], records())
    for key in KEYS:
        assert read(key).json() == {"record": records()[key]}

    assert register(second) == 200
    assert coordinator.shards == [first, second] == coordinator.load_shards()
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_stale_copies_are_not_brought_back(new_shard, shard_client):
    first, second, third = new_shard(), new_shard(), new_shard()
    assert register(first) == 200 and register(second) == 200
    old, new = Ring([first, second]), Ring([first, second, third])
    # two keys that will move to the third shard
    deleted, replaced = [
        str(i) for i in range(1000) if new.lookup("users", str(i)) == third
    ][:2]
    create({"id": replaced, "v": "new"})
    for key in (deleted, replaced):
        other = second if old.lookup("users", key) == first else first
        row = {"table": "users", "partition_key": key, "sort_key": "", "record": {"id": key, "v": "stale"}}
        assert shard_client.post(f"{other}/put", json=row).status_code == 200

    assert register(third) == 200
    assert read(deleted).status_code == 404
    assert read(replaced).json()["record"]["v"] == "new"


def test_unreachable_new_shard_keeps_the_ring_and_a_rerun_succeeds(new_shard, shard_client):
    first, port = new_shard(), free_port()
    second = f"http://127.0.0.1:{port}"
    assert register(first) == 200
    for record in records().values():
        create(record)

    assert register(second) == 503
    assert coordinator.shards == [first] == coordinator.load_shards()
    assert read("1").status_code == 200

    new_shard(port)
    assert register(second) == 200
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_failure_in_the_middle_of_the_copy(new_shard, shard_client, monkeypatch):
    first, second = new_shard(), new_shard()
    assert register(first) == 200
    for record in records().values():
        create(record)
    send, puts = coordinator.send, []

    async def failing_send(http, address, path, row):
        if path == "/put":
            puts.append(row)
            if len(puts) == 3:
                raise httpx.ConnectError("lost connection")
        await send(http, address, path, row)

    monkeypatch.setattr(coordinator, "send", failing_send)
    assert register(second) == 503
    assert coordinator.shards == [first]
    assert rows_of(shard_client, first).keys() == set(KEYS)

    monkeypatch.setattr(coordinator, "send", send)
    assert register(second) == 200
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_record_request_waits_for_the_exclusive_lock(new_shard):
    assert register(new_shard()) == 200

    async def scenario():
        transport = httpx.ASGITransport(app=coordinator.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://c") as c:
            async with coordinator.lock.exclusive():
                request = asyncio.create_task(
                    c.post("/exists", json={"table": "users", "key": {"id": "1"}})
                )
                await asyncio.sleep(0.2)
                assert not request.done()
            assert (await request).status_code == 200

    asyncio.run(scenario())


def test_readers_share_and_a_waiting_writer_goes_before_new_readers():
    async def scenario():
        lock, order = coordinator.RWLock(), []
        release = asyncio.Event()

        async def hold(mode, name):
            async with mode():
                order.append(name)
                await release.wait()

        tasks = []
        for mode, name in [(lock.shared, "r1"), (lock.shared, "r2"), (lock.exclusive, "w"), (lock.shared, "r3")]:
            tasks.append(asyncio.create_task(hold(mode, name)))
            await asyncio.sleep(0.01)
        assert order == ["r1", "r2"]
        release.set()
        await asyncio.gather(*tasks)
        assert order == ["r1", "r2", "w", "r3"]

    asyncio.run(scenario())


def test_self_registration_and_coordinator_restart(start_server, shard_client, tmp_path):
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    env = {"TABLES_FILE": str(tmp_path / "t.json"), "SHARDS_FILE": str(tmp_path / "s.json")}

    def call(path, body):
        return shard_client.post(url + path, json=body)

    def start_self_registering_shard():
        shard_port = free_port()
        address = f"http://127.0.0.1:{shard_port}"
        start_server("shard", shard_port, {"COORDINATOR_URL": url, "SHARD_ADDRESS": address})
        for _ in range(50):
            saved = tmp_path / "s.json"
            if saved.exists() and address in saved.read_text():
                return address
            time.sleep(0.1)
        pytest.fail("the shard did not register itself")

    process = start_server("coordinator", port, env)
    assert call("/create-table", {"name": "users", "partition_key": "id"}).status_code == 200
    first = start_self_registering_shard()
    for record in records().values():
        assert call("/create", {"table": "users", "record": record}).status_code == 200
    second = start_self_registering_shard()  # joins a ring with data

    process.terminate()
    process.wait()
    start_server("coordinator", port, env)
    for key in KEYS:
        assert call("/read", {"table": "users", "key": {"id": key}}).json() == {"record": records()[key]}
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_shard_started_before_the_coordinator_registers(start_server, shard_client, tmp_path):
    port, shard_port = free_port(), free_port()
    address = f"http://127.0.0.1:{shard_port}"
    shards_file = tmp_path / "s.json"

    shard = start_server(
        "shard", shard_port, {"COORDINATOR_URL": f"http://127.0.0.1:{port}", "SHARD_ADDRESS": address}
    )
    time.sleep(2)  # the first attempts fail: nothing listens on the coordinator port
    assert shard.poll() is None
    assert shard_client.post(f"{address}/scan").status_code == 200

    start_server("coordinator", port, {"TABLES_FILE": str(tmp_path / "t.json"), "SHARDS_FILE": str(shards_file)})
    for _ in range(150):
        if shards_file.exists() and address in shards_file.read_text():
            return
        time.sleep(0.1)
    pytest.fail("the shard did not register itself")
