from types import SimpleNamespace

import pytest
from conftest import ShardProcesses, wait_writable
from fastapi.testclient import TestClient

from capstone import coordinator
from capstone.ring import Ring

client = TestClient(coordinator.app)


@pytest.fixture(scope="module", autouse=True)
def coordinator_lifespan():
    with client:
        yield


@pytest.fixture
def shard(start_server, tmp_path, monkeypatch):
    """One shard of three real replicas, all listed by the coordinator."""
    processes = ShardProcesses(start_server, tmp_path)
    wait_writable(processes.urls[0])
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    monkeypatch.setattr(coordinator, "tables", {})
    monkeypatch.setattr(coordinator, "turns", {})
    monkeypatch.setattr(
        coordinator,
        "shards",
        {
            "a": coordinator.Shard(
                leader=processes.urls[0], followers=processes.urls[1:], joined=True
            )
        },
    )
    monkeypatch.setattr(coordinator, "ring", Ring(["a"]))
    assert (
        client.post("/create-table", json={"name": "users", "partition_key": "id"}).status_code
        == 200
    )
    return processes


def create(value="A"):
    return client.post("/create", json={"table": "users", "record": {"id": "1", "v": value}})


def read():
    return client.post("/read", json={"table": "users", "key": {"id": "1"}})


def read_all_pairs(count=6):
    """Enough reads to ask every pair of replicas."""
    return [read().status_code for _ in range(count)]


def test_reads_are_spread_over_the_three_replicas(shard, monkeypatch):
    assert create().status_code == 200
    asked, ask = [], coordinator.ask

    async def counting_ask(address, path, body):
        asked.append(address)
        return await ask(address, path, body)

    monkeypatch.setattr(coordinator, "ask", counting_ask)
    for _ in range(30):
        assert read().status_code == 200
    assert [asked.count(url) for url in shard.urls] == [20, 20, 20]


def test_one_follower_down_and_still_listed(shard):
    assert create().status_code == 200
    shard.stop(1)
    assert read_all_pairs() == [200] * 6


def test_leader_down_and_followers_agree(shard):
    assert create().status_code == 200
    shard.stop(0)
    assert read_all_pairs() == [200] * 6


def test_two_replicas_down(shard):
    assert create().status_code == 200
    shard.stop(1)
    shard.stop(2)
    assert read_all_pairs() == [503] * 6


def test_leader_down_and_the_followers_have_different_records(shard):
    assert create("old").status_code == 200
    shard.stop(2)
    assert create("new").status_code == 200  # on the leader and the first follower
    shard.stop(0)
    shard.restart(2)  # has "old" and cannot catch up
    assert read_all_pairs() == [503] * 6


class FakeLeader:
    """Stands in for the shared client: only /commit is called on it."""

    def __init__(self, status):
        self.status, self.offsets = status, []

    async def post(self, url, json):
        assert url.endswith("/commit")
        self.offsets.append(json["offset"])
        return SimpleNamespace(status_code=self.status)


@pytest.fixture
def two_answers(shard, monkeypatch):
    """The two asked replicas answer different records; the one at offset 5 is newer."""
    answers = {
        url: {"record": {"id": "1", "v": str(i)}, "offset": i + 4}
        for i, url in enumerate(shard.urls[:2])
    }

    async def ask(address, path, body):
        return answers.get(address)

    monkeypatch.setattr(coordinator, "ask", ask)
    monkeypatch.setattr(
        coordinator, "turns", {"a": 0}
    )  # the pair of the leader and the first follower
    return answers


def test_different_records_are_returned_after_the_leader_confirmed(
    two_answers, monkeypatch, capsys
):
    leader = FakeLeader(200)
    monkeypatch.setattr(coordinator, "shard_client", leader)
    assert read().json() == {"record": {"id": "1", "v": "1"}}
    assert leader.offsets == [5]
    assert '"ReadRepairs": 1' in capsys.readouterr().out


def test_different_records_without_confirmation_fail(two_answers, monkeypatch, capsys):
    monkeypatch.setattr(coordinator, "shard_client", FakeLeader(504))
    assert read().status_code == 503
    assert "ReadRepairs" not in capsys.readouterr().out
