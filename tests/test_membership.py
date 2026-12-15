import asyncio
import json
import time

import httpx
import pytest
from conftest import ShardProcesses, free_port, wait_writable
from fastapi.testclient import TestClient

from capstone import coordinator
from capstone.ring import Ring

client = TestClient(coordinator.app)


@pytest.fixture(scope="module", autouse=True)
def coordinator_lifespan():
    with client:  # runs the lifespan, which opens the shared client to the shards
        yield


@pytest.fixture(autouse=True)
def empty_coordinator(tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    monkeypatch.setattr(coordinator, "SHARDS_FILE", tmp_path / "shards.json")
    monkeypatch.setattr(coordinator, "tables", {})
    monkeypatch.setattr(coordinator, "shards", {})
    monkeypatch.setattr(coordinator, "turns", {})
    monkeypatch.setattr(coordinator, "ring", Ring([]))
    monkeypatch.setattr(coordinator, "lock", coordinator.RWLock())
    monkeypatch.setattr(coordinator, "write_gate", asyncio.Event())
    coordinator.write_gate.set()
    monkeypatch.setattr(coordinator, "migration", asyncio.Lock())
    monkeypatch.setattr(coordinator, "join_states", {})
    monkeypatch.setattr(coordinator, "join_tasks", {})
    assert (
        client.post("/create-table", json={"name": "users", "partition_key": "id"}).status_code
        == 200
    )


class Shard:
    """A replica set of three processes under a name."""

    def __init__(self, name, processes):
        self.name = name
        self.leader, *self.followers = processes.urls
        self.processes = processes


@pytest.fixture
def new_shard(start_server, tmp_path_factory):
    def start(name):
        processes = ShardProcesses(start_server, tmp_path_factory.mktemp(name))
        wait_writable(processes.urls[0])
        return Shard(name, processes)

    return start


def report(name, leader, followers):
    return client.post(
        "/register-shard", json={"name": name, "leader": leader, "followers": followers}
    ).status_code


def join(name):
    """Ask to join and wait for the background task. 200 when the shard is in the ring, else 503."""
    assert client.post("/join-shard", json={"name": name}).status_code == 200
    while (state := client.get(f"/join-status/{name}").json())["state"] == "running":
        time.sleep(0.05)
    return 200 if state["state"] == "done" else 503


def register(shard):
    """What a leader does: report its followers, then ask to join. Returns the status of the join."""
    assert report(shard.name, shard.leader, shard.followers) == 200
    return join(shard.name)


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
    return {key: {"id": key, "text": "a b"} for key in KEYS}


def assert_each_row_on_its_owner(shard_client, shards, expected):
    ring = Ring([shard.name for shard in shards])
    for shard in shards:
        owned = {k: v for k, v in expected.items() if ring.lookup("users", k) == shard.name}
        assert rows_of(shard_client, shard.leader) == owned


def test_invalid_report_is_400_and_stores_nothing():
    assert report("", "http://x", []) == 400
    assert report("a", "", []) == 400
    assert coordinator.shards == {}


def test_get_shards_lists_only_the_shards_in_the_ring(monkeypatch):
    monkeypatch.setattr(
        coordinator,
        "shards",
        {
            "b": coordinator.Shard(leader="l", followers=[], joined=True),
            "a": coordinator.Shard(leader="l", followers=[], joined=True),
            "c": coordinator.Shard(leader="l", followers=[]),  # reported, not joined
        },
    )
    assert client.get("/get-shards").json() == {"shards": ["a", "b"]}


def test_join_of_an_unreported_shard_is_404():
    assert client.post("/join-shard", json={"name": "a"}).status_code == 404


def test_report_stores_the_shard_without_adding_it_to_the_ring(new_shard):
    first = new_shard("a")
    assert report("a", first.leader, first.followers) == 200
    assert coordinator.shards["a"].followers == first.followers
    assert coordinator.ring.lookup("users", "1") is None
    assert coordinator.load_shards() == coordinator.shards

    other = first.followers[:1]  # a new list replaces the old one, the ring is unchanged
    assert report("a", first.leader, other) == 200
    assert coordinator.shards["a"].followers == other
    assert coordinator.ring.lookup("users", "1") is None


def test_join_moves_rows_and_registering_again_changes_nothing(new_shard, shard_client):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    for record in records().values():
        create(record)
    assert register(second) == 200
    assert 0 < len(rows_of(shard_client, second.leader)) < len(KEYS)
    assert_each_row_on_its_owner(shard_client, [first, second], records())
    for key in KEYS:
        assert read(key).json() == {"record": records()[key]}

    assert register(second) == 200
    assert list(coordinator.shards) == ["a", "b"]
    assert coordinator.load_shards() == coordinator.shards
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_join_reads_each_old_shard_once(new_shard, monkeypatch):
    first, second, third = new_shard("a"), new_shard("b"), new_shard("c")
    assert register(first) == 200 and register(second) == 200
    for record in records().values():
        create(record)
    scanned = []
    scan = coordinator.scan

    def counting_scan(http, address):
        scanned.append(address)
        return scan(http, address)

    monkeypatch.setattr(coordinator, "scan", counting_scan)
    assert register(third) == 200
    # the writes wait for every scan, so each old shard is read once, the new one once
    assert sorted(scanned) == sorted([first.leader, second.leader, third.leader])


def test_stale_copies_are_not_brought_back(new_shard, shard_client):
    first, second, third = new_shard("a"), new_shard("b"), new_shard("c")
    assert register(first) == 200 and register(second) == 200
    old, new = Ring(["a", "b"]), Ring(["a", "b", "c"])
    # two keys that will move to the third shard
    deleted, replaced = [str(i) for i in range(1000) if new.lookup("users", str(i)) == "c"][:2]
    create({"id": replaced, "v": "new"})
    for key in (deleted, replaced):
        other = second if old.lookup("users", key) == "a" else first
        row = {
            "table": "users",
            "partition_key": key,
            "sort_key": "",
            "record": {"id": key, "v": "stale"},
        }
        assert shard_client.post(f"{other.leader}/put", json=row).status_code == 200

    assert register(third) == 200
    assert read(deleted).status_code == 404
    assert read(replaced).json()["record"]["v"] == "new"


def test_unreachable_new_shard_keeps_the_ring_and_a_rerun_succeeds(new_shard, shard_client):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    for record in records().values():
        create(record)

    assert report("b", f"http://127.0.0.1:{free_port()}", second.followers) == 200
    assert join("b") == 503
    assert not coordinator.shards["b"].joined
    assert read("1").status_code == 200

    assert register(second) == 200  # the leader is back under its address
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_failure_in_the_middle_of_the_copy(new_shard, shard_client, monkeypatch):
    first, second = new_shard("a"), new_shard("b")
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
    assert not coordinator.shards["b"].joined
    assert rows_of(shard_client, first.leader).keys() == set(KEYS)

    monkeypatch.setattr(coordinator, "send", send)
    assert register(second) == 200
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_record_request_waits_for_the_exclusive_lock(new_shard, monkeypatch):
    assert register(new_shard("a")) == 200

    async def scenario():
        transport = httpx.ASGITransport(app=coordinator.app)
        async with (
            httpx.AsyncClient(trust_env=False) as shards,
            httpx.AsyncClient(transport=transport, base_url="http://c") as c,
        ):
            # the shared client of the module belongs to another event loop
            monkeypatch.setattr(coordinator, "shard_client", shards)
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
        for mode, name in [
            (lock.shared, "r1"),
            (lock.shared, "r2"),
            (lock.exclusive, "w"),
            (lock.shared, "r3"),
        ]:
            tasks.append(asyncio.create_task(hold(mode, name)))
            await asyncio.sleep(0.01)
        assert order == ["r1", "r2"]
        release.set()
        await asyncio.gather(*tasks)
        assert order == ["r1", "r2", "w", "r3"]

    asyncio.run(scenario())


def wait_for_file(path, text, seconds=15):
    deadline = time.monotonic() + seconds
    while not (path.exists() and text in path.read_text()):
        assert time.monotonic() < deadline, f"{text!r} not in {path}"
        time.sleep(0.1)


def wait_for_shard(path, name, seconds=15):
    """Wait until the shard is in the ring with both followers listed."""
    deadline = time.monotonic() + seconds
    while True:
        shard = json.loads(path.read_text()).get(name) if path.exists() else None
        if shard and shard["joined"] and len(shard["followers"]) == 2:
            return
        assert time.monotonic() < deadline, f"{name} did not register"
        time.sleep(0.1)


def test_self_registration_and_coordinator_restart(start_server, shard_client, tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("self")
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    env = {"TABLES_FILE": str(tmp_path / "t.json"), "SHARDS_FILE": str(tmp_path / "s.json")}

    def call(path, body):
        return shard_client.post(url + path, json=body)

    def start_self_registering_shard(name):
        processes = ShardProcesses(
            start_server, tmp_path_factory.mktemp(name), coordinator_url=url, name=name
        )
        wait_for_shard(tmp_path / "s.json", name)
        deadline = time.monotonic() + 15  # the old copies are deleted after the switch
        while shard_client.get(f"{url}/join-status/{name}").json()["state"] != "done":
            assert time.monotonic() < deadline, f"{name} did not finish the join"
            time.sleep(0.1)
        return Shard(name, processes)

    process = start_server("coordinator", port, env)
    assert call("/create-table", {"name": "users", "partition_key": "id"}).status_code == 200
    first = start_self_registering_shard("a")
    for record in records().values():
        assert call("/create", {"table": "users", "record": record}).status_code == 200
    second = start_self_registering_shard("b")  # joins a ring with data

    process.terminate()
    process.wait()
    start_server("coordinator", port, env)
    for key in KEYS:
        assert call("/read", {"table": "users", "key": {"id": key}}).json() == {
            "record": records()[key]
        }
    assert_each_row_on_its_owner(shard_client, [first, second], records())


def test_leader_counts_followers_only_after_the_coordinator_accepted_the_list(
    start_server, shard_client, tmp_path_factory
):
    tmp_path = tmp_path_factory.mktemp("late")
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    shards_file = tmp_path / "s.json"
    processes = ShardProcesses(
        start_server, tmp_path_factory.mktemp("a"), coordinator_url=url, name="a"
    )
    leader = processes.urls[0]
    entry = {"table": "users", "partition_key": "1", "sort_key": "", "record": {"id": "1"}}

    time.sleep(2)  # the first reports fail: nothing listens on the coordinator port
    assert processes.processes[0].poll() is None
    assert shard_client.post(f"{leader}/scan").status_code == 200
    assert (
        shard_client.post(f"{leader}/put", json=entry).status_code == 504
    )  # no follower is counted

    start_server(
        "coordinator",
        port,
        {"TABLES_FILE": str(tmp_path / "t.json"), "SHARDS_FILE": str(shards_file)},
    )
    wait_for_file(shards_file, '"joined": true')
    assert shard_client.post(f"{leader}/put", json=entry).status_code == 200


def leave(name):
    return client.post("/leave-shard", json={"name": name}).status_code


def test_leave_moves_all_rows_to_the_remaining_shard(new_shard, shard_client):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    for record in records().values():
        create(record)
    assert register(second) == 200

    assert leave("b") == 200
    assert not coordinator.shards["b"].joined and coordinator.load_shards() == coordinator.shards
    assert client.get("/get-shards").json() == {"shards": ["a"]}
    assert rows_of(shard_client, first.leader) == records()
    for key in KEYS:
        assert read(key).json() == {"record": records()[key]}
    assert leave("b") == 200  # repeated: nothing changes


def test_leave_of_an_unknown_shard_is_404_and_of_the_last_shard_is_409(new_shard):
    assert leave("x") == 404
    assert register(new_shard("a")) == 200
    assert leave("a") == 409
    assert coordinator.shards["a"].joined


def test_failed_copy_keeps_the_ring_and_writes_resume(new_shard, shard_client, monkeypatch):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    for record in records().values():
        create(record)
    assert register(second) == 200
    send = coordinator.send

    async def failing_send(http, address, path, row):
        raise httpx.ConnectError("lost connection")

    monkeypatch.setattr(coordinator, "send", failing_send)
    assert leave("b") == 503
    assert coordinator.shards["b"].joined and coordinator.write_gate.is_set()
    create({"id": "after", "text": "x"})  # a write is not stuck behind the gate
    assert read("after").status_code == 200

    monkeypatch.setattr(coordinator, "send", send)
    assert leave("b") == 200
    assert rows_of(shard_client, first.leader).keys() == {*KEYS, "after"}


def test_reads_continue_and_writes_wait_while_the_keys_move(new_shard, monkeypatch):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    for record in records().values():
        create(record)
    assert register(second) == 200

    async def scenario():
        transport = httpx.ASGITransport(app=coordinator.app)
        async with (
            httpx.AsyncClient(trust_env=False) as shards,
            httpx.AsyncClient(transport=transport, base_url="http://c") as c,
        ):
            monkeypatch.setattr(coordinator, "shard_client", shards)
            copying, release = asyncio.Event(), asyncio.Event()
            send = coordinator.send

            async def slow_send(http, address, path, row):
                copying.set()
                await release.wait()
                await send(http, address, path, row)

            monkeypatch.setattr(coordinator, "send", slow_send)
            move = asyncio.create_task(c.post("/leave-shard", json={"name": "b"}))
            await asyncio.wait_for(copying.wait(), 5)
            answer = await c.post("/exists", json={"table": "users", "key": {"id": "1"}})
            assert answer.status_code == 200  # a read during the move
            write = asyncio.create_task(
                c.post("/create", json={"table": "users", "record": {"id": "new", "text": "x"}})
            )
            await asyncio.sleep(0.2)
            assert not write.done()  # a write waits
            release.set()
            assert (await move).status_code == 200
            assert (await write).status_code == 200

    asyncio.run(scenario())


def test_reads_continue_and_writes_wait_while_the_keys_move_to_a_joining_shard(
    new_shard, monkeypatch
):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    for record in records().values():
        create(record)
    assert report("b", second.leader, second.followers) == 200

    async def scenario():
        transport = httpx.ASGITransport(app=coordinator.app)
        async with (
            httpx.AsyncClient(trust_env=False) as shards,
            httpx.AsyncClient(transport=transport, base_url="http://c") as c,
        ):
            monkeypatch.setattr(coordinator, "shard_client", shards)
            copying, release = asyncio.Event(), asyncio.Event()
            send = coordinator.send

            async def slow_send(http, address, path, row):
                copying.set()
                await release.wait()
                await send(http, address, path, row)

            monkeypatch.setattr(coordinator, "send", slow_send)
            answer = await c.post("/join-shard", json={"name": "b"})
            assert answer.json()["state"] == "running"  # it answers at once
            await asyncio.wait_for(copying.wait(), 5)
            again = await c.post("/join-shard", json={"name": "b"})
            assert again.json()["state"] == "running" and len(coordinator.join_tasks) == 1
            answer = await c.post("/exists", json={"table": "users", "key": {"id": "1"}})
            assert answer.status_code == 200  # a read during the move
            write = asyncio.create_task(
                c.post("/create", json={"table": "users", "record": {"id": "new", "text": "x"}})
            )
            await asyncio.sleep(0.2)
            assert not write.done()  # a write waits
            release.set()
            assert (await write).status_code == 200
            await asyncio.gather(*coordinator.join_tasks.values())
            status = await c.get("/join-status/b")
            assert status.json()["state"] == "done"

    asyncio.run(scenario())
    assert coordinator.shards["b"].joined


def test_failed_join_reports_the_reason_and_the_status_of_an_unknown_shard_is_404(
    new_shard, monkeypatch
):
    first, second = new_shard("a"), new_shard("b")
    assert register(first) == 200
    create({"id": "1", "text": "x"})
    assert report("b", f"http://127.0.0.1:{free_port()}", second.followers) == 200
    assert client.get("/join-status/b").json() == {"state": "idle", "error": None}
    assert join("b") == 503
    status = client.get("/join-status/b").json()
    assert status["state"] == "failed" and "ConnectError" in status["error"]
    assert client.get("/join-status/x").status_code == 404
