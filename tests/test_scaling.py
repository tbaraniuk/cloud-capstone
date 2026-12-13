import json
from datetime import UTC, datetime, timedelta

import pytest

from capstone import scaling

EVENT = {"pathParameters": {"id": "shards"}}


class FakeEcs:
    """describe_services over a dict: service name -> desired count."""

    def __init__(self, counts, started=None):
        self.counts = counts
        self.started = started or {}  # service name -> time of its "has started" event
        self.updates = []

    def update_service(self, cluster, service, desiredCount):
        self.counts[service] = desiredCount
        self.updates.append(service)

    def describe_services(self, cluster, services):
        return {
            "services": [
                {
                    "serviceName": n,
                    "desiredCount": self.counts[n],
                    "events": [
                        {
                            "createdAt": self.started[n],
                            "message": f"(service {n}) has started 1 tasks",
                        }
                    ]
                    if n in self.started
                    else [],
                }
                for n in services
                if n in self.counts
            ]
        }


def counts(*running):
    return {f"shard-{i}-{r}": int(str(i) in running) for i in (1, 2, 3) for r in scaling.REPLICAS}


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    monkeypatch.setenv("CLUSTER", "capstone")
    monkeypatch.setenv("SHARD_IDS", "1,2,3")
    monkeypatch.setenv("COORDINATOR_URL", "http://coordinator")
    monkeypatch.setenv("MAX_CAPACITY", "3")
    monkeypatch.setenv("MIN_CAPACITY", "2")
    monkeypatch.setenv("COOLDOWN", "300")


def get(running, joined):
    response = scaling.get_handler(EVENT, None, FakeEcs(counts(*running)), lambda url: joined)
    assert response["statusCode"] == 200
    return json.loads(response["body"])


def test_shard_started_but_not_in_the_ring_is_in_progress():
    body = get(running=("1", "2", "3"), joined=2)
    assert (body["desiredCapacity"], body["actualCapacity"]) == (3, 2)
    assert body["scalingStatus"] == "InProgress"


def test_shard_in_the_ring_is_successful():
    body = get(running=("1", "2", "3"), joined=3)
    assert (body["desiredCapacity"], body["actualCapacity"]) == (3, 3)
    assert body["scalingStatus"] == "Successful"
    assert body["resourceName"] == body["dimensionName"] == "shards"


def test_shard_with_one_service_started_is_not_counted():
    fake = counts("1", "2")
    fake["shard-3-a"] = 1
    response = scaling.get_handler(EVENT, None, FakeEcs(fake), lambda url: 2)
    assert json.loads(response["body"])["desiredCapacity"] == 2


def patch(ecs, wanted):
    response = scaling.patch_handler({"body": json.dumps({"desiredCapacity": wanted})}, None, ecs)
    assert response["statusCode"] == 200
    return json.loads(response["body"])


def test_patch_starts_the_three_services_of_the_next_shard():
    ecs = FakeEcs(counts("1", "2"))
    assert patch(ecs, 3) == {"desiredCapacity": 3}
    assert sorted(ecs.updates) == ["shard-3-a", "shard-3-b", "shard-3-c"]
    assert all(ecs.counts[f"shard-3-{r}"] == 1 for r in scaling.REPLICAS)


def test_repeated_patch_changes_nothing():
    ecs = FakeEcs(counts("1", "2"))
    patch(ecs, 3)
    ecs.updates.clear()
    assert patch(ecs, 3) == {"desiredCapacity": 3}
    assert ecs.updates == []


def test_patch_finishes_a_shard_started_halfway():
    fake = counts("1", "2")
    fake["shard-3-a"] = 1
    ecs = FakeEcs(fake)
    patch(ecs, 3)
    assert sorted(ecs.updates) == ["shard-3-b", "shard-3-c"]


def test_patch_above_the_maximum_changes_nothing():
    ecs = FakeEcs(counts("1", "2"))
    assert patch(ecs, 4) == {"desiredCapacity": 2}
    assert ecs.updates == []


def test_patch_at_the_maximum_changes_nothing():
    ecs = FakeEcs(counts("1", "2", "3"))
    assert patch(ecs, 3) == {"desiredCapacity": 3}
    assert ecs.updates == []


NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def started_ago(seconds, *shards):
    return {f"shard-{i}-{r}": NOW - timedelta(seconds=seconds) for i in shards for r in "abc"}


def test_patch_inside_the_cooldown_changes_nothing_and_returns_the_current_capacity():
    ecs = FakeEcs(counts("1", "2"), started_ago(60, 2))
    response = scaling.patch_handler({"body": json.dumps({"desiredCapacity": 3})}, None, ecs, NOW)
    # so the target is not stuck, and the reason is there for the reader
    assert json.loads(response["body"]) == {"desiredCapacity": 2, "reason": "cooldown"}
    assert ecs.updates == []


def test_patch_after_the_cooldown_adds_the_shard():
    ecs = FakeEcs(counts("1", "2"), started_ago(600, 2))
    scaling.patch_handler({"body": json.dumps({"desiredCapacity": 3})}, None, ecs, NOW)
    assert len(ecs.updates) == 3


def test_patch_with_no_start_event_listed_has_no_cooldown():
    ecs = FakeEcs(counts("1", "2"))
    scaling.patch_handler({"body": json.dumps({"desiredCapacity": 3})}, None, ecs, NOW)
    assert len(ecs.updates) == 3


def invoke(ecs, action, leave=None, send=None, now=NOW):
    """What the webhook does at an approved button. Returns the result, the chat, the leaves."""
    chat, left = [], []
    result = scaling.patch_handler(
        {"action": action, "chat_id": 7},
        None,
        ecs,
        now,
        leave or left.append,
        send or (lambda chat_id, text: chat.append((chat_id, text))),
    )
    return result, chat, left


def test_add_by_the_button_starts_the_next_shard_and_tells_the_chat():
    ecs = FakeEcs(counts("1", "2"))
    result, chat, _ = invoke(ecs, "add_shard")
    assert result == {"ok": True, "action": "add_shard", "shard": "3", "running": 3}
    assert sorted(ecs.updates) == ["shard-3-a", "shard-3-b", "shard-3-c"]
    assert chat == [(7, "12:00 UTC\nShard 3 added. 3 of 3 shards run. Cooldown 300 s.")]


def test_remove_takes_the_highest_shard_and_the_keys_move_before_it_stops():
    ecs = FakeEcs(counts("1", "2", "3"))
    order = []
    result, chat, _ = invoke(
        ecs, "remove_shard", leave=lambda name: order.append((name, len(ecs.updates)))
    )
    assert order == [("shard-3", 0)]  # no service was stopped when the move was asked
    assert result == {"ok": True, "action": "remove_shard", "shard": "3", "running": 2}
    assert all(ecs.counts[f"shard-3-{r}"] == 0 for r in scaling.REPLICAS)
    assert chat == [(7, "12:00 UTC\nShard 3 removed. 2 of 3 shards run. Cooldown 300 s.")]


def test_a_failed_move_stops_nothing_and_says_why():
    def failing(name):
        raise OSError("coordinator unreachable")

    ecs = FakeEcs(counts("1", "2", "3"))
    result, chat, _ = invoke(ecs, "remove_shard", leave=failing)
    assert result["ok"] is False and ecs.updates == []
    assert chat == [(7, "12:00 UTC\nRefused: the keys could not be moved.")]


@pytest.mark.parametrize(
    ("running", "action", "reason"),
    [
        (("1", "2", "3"), "add_shard", "maximum number of shards"),
        (("1", "2"), "remove_shard", "minimum number of shards"),
        (("1", "2"), "rebalance", "rebalance is not supported"),
    ],
)
def test_refusals_change_nothing_and_give_the_reason(running, action, reason):
    ecs = FakeEcs(counts(*running))
    result, chat, left = invoke(ecs, action)
    assert result["reason"] == reason and ecs.updates == [] and left == []
    assert chat == [(7, f"12:00 UTC\nRefused: {reason}.")]


def test_the_executor_decides_on_the_state_at_the_press_not_on_the_proposal():
    ecs = FakeEcs(counts("1", "2"))
    invoke(ecs, "add_shard")  # another actor already added the shard
    ecs.updates.clear()
    result, _, _ = invoke(ecs, "add_shard")  # the old proposal is pressed
    assert result["reason"] == "maximum number of shards" and ecs.updates == []


def test_add_and_removal_count_in_the_same_cooldown():
    ecs = FakeEcs(counts("1", "2"))
    invoke(ecs, "add_shard")
    for service in ecs.updates:  # the start events that ECS writes after the update
        ecs.started[service] = NOW - timedelta(seconds=10)
    ecs.updates.clear()
    assert invoke(ecs, "remove_shard")[0]["reason"] == "cooldown"
    assert ecs.updates == []


def test_a_removal_counts_in_the_cooldown_though_the_shard_no_longer_runs():
    ecs = FakeEcs(counts("1", "2"), started_ago(10, 3))  # the stop event of shard 3
    assert invoke(ecs, "add_shard")[0]["reason"] == "cooldown"


def patch_at(ecs, wanted):
    response = scaling.patch_handler(
        {"body": json.dumps({"desiredCapacity": wanted})}, None, ecs, NOW
    )
    return json.loads(response["body"])


def test_patch_never_removes_a_shard():
    ecs = FakeEcs(counts("1", "2", "3"))
    assert patch_at(ecs, 2) == {"desiredCapacity": 3} and ecs.updates == []


def test_telegram_down_keeps_the_change():
    def down(chat_id, text):
        raise OSError("telegram down")

    ecs = FakeEcs(counts("1", "2"))
    result, _, _ = invoke(ecs, "add_shard", send=down)
    assert result["ok"] is True and len(ecs.updates) == 3
