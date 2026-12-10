import asyncio
import json
import shutil
import time

import httpx
import pytest
from conftest import ShardProcesses
from fastapi.testclient import TestClient

from capstone import shard
from capstone.replication.followers import Followers
from capstone.replication.journal import Journal

KEY = {"table": "users", "partition_key": "u1", "sort_key": ""}


@pytest.fixture
def shard_processes(start_server, tmp_path):
    return ShardProcesses(start_server, tmp_path)


def post(url, path, body):
    return httpx.post(url + path, json=body, trust_env=False, timeout=5)


def put(url, value="A", key=KEY):
    return post(url, "/put", key | {"record": {"v": value}})


def wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not met"
        time.sleep(0.05)


def put_when_followers_joined(leader):
    """The leader counts a follower only after its first request."""
    wait_for(lambda: put(leader, "first").status_code == 200)


def log_offsets(tmp_path, replica):
    offsets = []
    for path in sorted((tmp_path / str(replica)).glob("*.log")):
        offsets += [json.loads(line)["offset"] for line in path.read_text().splitlines()]
    return offsets


def test_write_reaches_followers(shard_processes):
    leader, f1, f2 = shard_processes.urls
    put_when_followers_joined(leader)
    assert put(leader, "B").status_code == 200
    for follower in (f1, f2):
        wait_for(
            lambda follower=follower: post(follower, "/get", KEY).json()["record"] == {"v": "B"}
        )


def test_follower_rejects_writes(shard_processes):
    assert put(shard_processes.urls[1]).status_code == 409


def test_write_quorum(shard_processes):
    leader = shard_processes.urls[0]
    put_when_followers_joined(leader)

    shard_processes.stop(1)
    assert put(leader, "one down").status_code == 200

    shard_processes.stop(2)
    assert put(leader, "two down").status_code == 504


def test_concurrent_writes(shard_processes, tmp_path):
    leader, f1, f2 = shard_processes.urls
    put_when_followers_joined(leader)  # offset 1

    async def many():
        async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
            body = lambda i: KEY | {"record": {"v": str(i)}}
            return await asyncio.gather(
                *(client.post(leader + "/put", json=body(i)) for i in range(20))
            )

    assert all(r.status_code == 200 for r in asyncio.run(many()))

    assert log_offsets(tmp_path, 0) == list(range(1, 22))
    last = json.loads(max((tmp_path / "0").glob("*.log")).read_text().splitlines()[-1])["record"]
    for follower in (f1, f2):
        wait_for(lambda follower=follower: post(follower, "/get", KEY).json()["record"] == last)
    assert post(leader, "/get", KEY).json()["record"] == last


def test_fetch_after_offset(tmp_path, monkeypatch):
    journal = Journal(tmp_path, 1000)
    journal.load()
    monkeypatch.setattr(shard, "ROLE", "leader")
    monkeypatch.setattr(shard, "journal", journal)
    monkeypatch.setattr(shard, "followers", Followers(10))
    monkeypatch.setattr(shard, "rows", {})
    for i in range(1, 6):
        shard.commit_locally({"offset": i, "op": "put", **KEY, "record": {"v": str(i)}})
    client = TestClient(shard.app)

    def fetch(offset):
        answer = client.post("/fetch", json={"address": "f1", "offset": offset}).json()
        return answer["last"], [e["offset"] for e in answer["entries"]]

    assert fetch(2) == (5, [3, 4, 5])
    assert fetch(4) == (5, [5])
    assert fetch(0) == (5, [1, 2, 3, 4, 5])


def test_follower_restart(shard_processes, tmp_path):
    leader = shard_processes.urls[0]
    put_when_followers_joined(leader)  # offset 1
    put(leader, "2")
    wait_for(lambda: log_offsets(tmp_path, 1) == [1, 2])

    shard_processes.stop(1)
    for i in range(3, 6):
        assert put(leader, str(i)).status_code == 200  # follower 2 acknowledges

    shard_processes.restart(1)
    wait_for(lambda: log_offsets(tmp_path, 1) == [1, 2, 3, 4, 5])  # nothing twice, nothing missing
    assert post(shard_processes.urls[1], "/get", KEY).json()["record"] == {"v": "5"}


def test_leader_restart(shard_processes, tmp_path):
    leader = shard_processes.urls[0]
    put_when_followers_joined(leader)  # offset 1
    put(leader, "2")

    shard_processes.restart(0)
    assert post(leader, "/get", KEY).json()["record"] == {"v": "2"}  # restored from its log
    wait_for(lambda: put(leader, "3").status_code == 200)  # the followers fill its list again

    assert log_offsets(tmp_path, 0)[:3] == [1, 2, 3]
    for follower in shard_processes.urls[1:]:
        wait_for(
            lambda follower=follower: post(follower, "/get", KEY).json()["record"] == {"v": "3"}
        )


def test_follower_snapshot(start_server, tmp_path):
    processes = ShardProcesses(start_server, tmp_path, ENTRIES_PER_SEGMENT="3")
    leader, f1, _ = processes.urls
    put_when_followers_joined(leader)

    processes.stop(1)
    for i in range(
        12
    ):  # the leader keeps only the last entries, the early ones are in its snapshot
        assert put(leader, str(i), key=KEY | {"partition_key": f"k{i}"}).status_code == 200

    processes.restart(1)
    for i in range(12):
        wait_for(
            lambda i=i: (
                post(f1, "/get", KEY | {"partition_key": f"k{i}"}).json()["record"] == {"v": str(i)}
            )
        )

    processes.restart(1)  # the installed snapshot is on its disk
    assert post(f1, "/get", KEY | {"partition_key": "k0"}).json()["record"] == {"v": "0"}


def replicated_everywhere(tmp_path):
    return log_offsets(tmp_path, 0) == log_offsets(tmp_path, 1) == log_offsets(tmp_path, 2) != []


def test_leader_disk_lost(shard_processes, tmp_path):
    leader = shard_processes.urls[0]
    put_when_followers_joined(leader)
    put(leader, "kept", key=KEY | {"partition_key": "a"})
    wait_for(lambda: replicated_everywhere(tmp_path))
    before = log_offsets(tmp_path, 1)

    shard_processes.stop(0)
    shutil.rmtree(tmp_path / "0")  # the task is replaced: an empty disk
    shard_processes.restart(0)
    wait_for(lambda: put(leader, "new").status_code == 200)

    assert post(leader, "/get", KEY | {"partition_key": "a"}).json()["record"] == {"v": "kept"}
    wait_for(lambda: len(log_offsets(tmp_path, 1)) > len(before))
    offsets = log_offsets(tmp_path, 1)
    assert offsets == list(range(1, len(offsets) + 1))  # the new entry continues the old offsets


def test_leader_disk_lost_follower_down(shard_processes, tmp_path):
    leader = shard_processes.urls[0]
    put_when_followers_joined(leader)
    put(leader, "kept", key=KEY | {"partition_key": "a"})
    wait_for(lambda: replicated_everywhere(tmp_path))

    shard_processes.stop(0)
    shutil.rmtree(tmp_path / "0")
    shard_processes.stop(2)
    shard_processes.restart(0)
    time.sleep(2)  # follower 1 has asked, follower 2 has not
    assert put(leader, "new").status_code == 503

    shard_processes.restart(2)
    wait_for(lambda: put(leader, "new").status_code == 200)
    assert post(leader, "/get", KEY | {"partition_key": "a"}).json()["record"] == {"v": "kept"}


def test_greater_offset_stops_writes(tmp_path, monkeypatch):
    async def nothing():
        pass

    journal = Journal(tmp_path, 1000)
    journal.load()
    monkeypatch.setattr(shard, "ROLE", "leader")
    monkeypatch.setattr(shard, "journal", journal)
    monkeypatch.setattr(shard, "followers", Followers(10))
    monkeypatch.setattr(shard, "rows", {})
    monkeypatch.setattr(shard, "catching_up", False)
    monkeypatch.setattr(shard, "catch_up", nothing)  # the catch-up itself is tested above
    monkeypatch.setattr(shard, "HOLD_SECONDS", 0.1)
    monkeypatch.setattr(shard, "changed", asyncio.Event())
    client = TestClient(shard.app)
    shard.commit_locally({"offset": 1, "op": "put", **KEY, "record": {"v": "1"}})

    assert client.post("/fetch", json={"address": "f1", "offset": 1}).status_code == 200
    assert not shard.catching_up

    assert client.post("/fetch", json={"address": "f1", "offset": 5}).status_code == 200
    assert shard.catching_up
    assert client.post("/put", json=KEY | {"record": {}}).status_code == 503


def commit(url, offset):
    return post(url, "/commit", {"offset": offset})


def test_commit(shard_processes, tmp_path):
    leader, f1, _ = shard_processes.urls
    put_when_followers_joined(leader)
    wait_for(lambda: replicated_everywhere(tmp_path))
    assert commit(leader, log_offsets(tmp_path, 0)[-1]).status_code == 200
    assert commit(f1, 1).status_code == 409

    shard_processes.stop(1)
    shard_processes.stop(2)
    assert put(leader, "x").status_code == 504  # the entry stays in the log of the leader
    unconfirmed = log_offsets(tmp_path, 0)[-1]
    assert commit(leader, unconfirmed).status_code == 504

    shard_processes.restart(1)  # it gets the entry, and its next request acknowledges it
    wait_for(lambda: commit(leader, unconfirmed).status_code == 200)


def test_empty_follower_rejects_reads(shard_processes, tmp_path):
    leader, f1, _ = shard_processes.urls
    put_when_followers_joined(leader)
    wait_for(lambda: replicated_everywhere(tmp_path))

    shard_processes.stop(0)  # the follower cannot catch up
    shard_processes.stop(1)
    shutil.rmtree(tmp_path / "1")
    shard_processes.restart(1)
    assert post(f1, "/get", KEY).status_code == 503
    assert post(f1, "/exists", KEY).status_code == 503

    shard_processes.restart(1)  # a restart before it has caught up
    assert post(f1, "/get", KEY).status_code == 503

    shard_processes.restart(0)
    wait_for(lambda: post(f1, "/get", KEY).status_code == 200)
    assert not (tmp_path / "1" / "catching-up").exists()
