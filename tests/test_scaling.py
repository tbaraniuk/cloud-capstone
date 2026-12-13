import json
from datetime import UTC, datetime, timedelta

import pytest

from capstone import scaling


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


NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def started_ago(seconds, *shards):
    return {f"shard-{i}-{r}": NOW - timedelta(seconds=seconds) for i in shards for r in "abc"}


def invoke(ecs, action, leave=None, send=None, now=NOW):
    """What the webhook does at an approved button. Returns the result, the chat, the leaves."""
    chat, left = [], []
    result = scaling.executor_handler(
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


def test_telegram_down_keeps_the_change():
    def down(chat_id, text):
        raise OSError("telegram down")

    ecs = FakeEcs(counts("1", "2"))
    result, _, _ = invoke(ecs, "add_shard", send=down)
    assert result["ok"] is True and len(ecs.updates) == 3


def sns(alarm, state="ALARM"):
    """The event of SNS with the message of a CloudWatch alarm."""
    message = {"AlarmName": alarm, "NewStateValue": state}
    return {"Records": [{"Sns": {"Message": json.dumps(message)}}]}


def invoke_sns(ecs, alarm, state="ALARM"):
    chat, left = [], []
    result = scaling.executor_handler(
        sns(alarm, state),
        None,
        ecs,
        NOW,
        left.append,
        lambda chat_id, text: chat.append((chat_id, text)),
    )
    return result, chat, left


@pytest.fixture
def notify_chat(monkeypatch):
    monkeypatch.setenv("NOTIFY_CHAT_ID", "42")


def test_p99_alarm_adds_a_shard_and_tells_the_notify_chat(notify_chat):
    ecs = FakeEcs(counts("1", "2"))
    result, chat, _ = invoke_sns(ecs, "capstone-coordinator-p99-latency")
    assert result == {"ok": True, "action": "add_shard", "shard": "3", "running": 3}
    assert sorted(ecs.updates) == ["shard-3-a", "shard-3-b", "shard-3-c"]
    assert chat == [(42, "12:00 UTC\nShard 3 added. 3 of 3 shards run. Cooldown 300 s.")]


def test_quiet_alarm_removes_a_shard(notify_chat):
    ecs = FakeEcs(counts("1", "2", "3"))
    result, chat, left = invoke_sns(ecs, "capstone-coordinator-p99-quiet")
    assert result == {"ok": True, "action": "remove_shard", "shard": "3", "running": 2}
    assert left == ["shard-3"] and chat[0][0] == 42


@pytest.mark.parametrize(
    ("alarm", "state"),
    [
        ("capstone-coordinator-p99-latency", "OK"),
        ("capstone-coordinator-p99-quiet", "OK"),
        ("capstone-node-down-coordinator", "ALARM"),
    ],
)
def test_ok_and_other_alarms_are_ignored(notify_chat, alarm, state):
    ecs = FakeEcs(counts("1", "2"))
    result, chat, left = invoke_sns(ecs, alarm, state)
    assert result["reason"] == "ignored"
    assert ecs.updates == [] and chat == [] and left == []


@pytest.mark.parametrize(
    ("alarm", "running", "reason"),
    [
        ("capstone-coordinator-p99-latency", ("1", "2", "3"), "maximum number of shards"),
        ("capstone-coordinator-p99-quiet", ("1", "2"), "minimum number of shards"),
    ],
)
def test_alarm_at_the_limit_is_refused_and_told(notify_chat, alarm, running, reason):
    ecs = FakeEcs(counts(*running))
    result, chat, _ = invoke_sns(ecs, alarm)
    assert result["reason"] == reason and ecs.updates == []
    assert chat == [(42, f"12:00 UTC\nRefused: {reason}.")]


def test_alarm_in_the_cooldown_is_refused(notify_chat):
    ecs = FakeEcs(counts("1", "2"), started_ago(10, 2))
    result, _, _ = invoke_sns(ecs, "capstone-coordinator-p99-latency")
    assert result["reason"] == "cooldown" and ecs.updates == []


def test_a_repeated_sns_message_adds_no_second_shard(notify_chat):
    ecs = FakeEcs(counts("1"))
    invoke_sns(ecs, "capstone-coordinator-p99-latency")
    for service in ecs.updates:  # the start events that ECS writes after the update
        ecs.started[service] = NOW - timedelta(seconds=2)
    ecs.updates.clear()
    result, _, _ = invoke_sns(ecs, "capstone-coordinator-p99-latency")
    assert result["reason"] == "cooldown" and ecs.updates == []
