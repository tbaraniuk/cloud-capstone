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
    assert json.loads(response["body"]) == {"desiredCapacity": 2}  # so the target is not stuck
    assert ecs.updates == []


def test_patch_after_the_cooldown_adds_the_shard():
    ecs = FakeEcs(counts("1", "2"), started_ago(600, 2))
    scaling.patch_handler({"body": json.dumps({"desiredCapacity": 3})}, None, ecs, NOW)
    assert len(ecs.updates) == 3


def test_patch_with_no_start_event_listed_has_no_cooldown():
    ecs = FakeEcs(counts("1", "2"))
    scaling.patch_handler({"body": json.dumps({"desiredCapacity": 3})}, None, ecs, NOW)
    assert len(ecs.updates) == 3


def agent(ecs, mode, action="add_shard", checked="add_shard"):
    event = {"mode": mode, "action": action, "checked": checked}
    return scaling.agent_handler(event, None, ecs, NOW)


@pytest.mark.parametrize("action", ["remove_shard", "rebalance"])
def test_agent_remove_and_rebalance_are_refused(action):
    ecs = FakeEcs(counts("1", "2"))
    assert agent(ecs, "check", action)["ok"] is False
    assert agent(ecs, "run", action, action)["ok"] is False
    assert ecs.updates == []


def test_agent_add_above_the_maximum_is_refused():
    ecs = FakeEcs(counts("1", "2", "3"))
    assert agent(ecs, "check") == {
        "ok": False,
        "reason": "maximum number of shards",
        "action": "add_shard",
    }


def test_agent_add_inside_the_cooldown_is_refused():
    ecs = FakeEcs(counts("1", "2"), started_ago(60, 2))
    assert agent(ecs, "check")["reason"] == "cooldown"


def test_agent_check_allows_add_and_changes_nothing():
    ecs = FakeEcs(counts("1", "2"))
    assert agent(ecs, "check")["ok"] is True
    assert ecs.updates == []


def test_agent_run_adds_the_shard():
    ecs = FakeEcs(counts("1", "2"))
    assert agent(ecs, "run")["ok"] is True
    assert sorted(ecs.updates) == ["shard-3-a", "shard-3-b", "shard-3-c"]


def test_agent_run_of_another_action_than_the_checked_one_is_not_run():
    ecs = FakeEcs(counts("1", "2"))
    assert agent(ecs, "run", "add_shard", "rebalance")["ok"] is False
    assert ecs.updates == []


def test_add_by_the_agent_and_add_by_patch_count_in_the_same_cooldown():
    ecs = FakeEcs(counts("1", "2"))
    agent(ecs, "run")
    for service in ecs.updates:  # the start events that ECS writes after the update
        ecs.started[service] = NOW - timedelta(seconds=10)
    ecs.updates.clear()
    response = scaling.patch_handler({"body": json.dumps({"desiredCapacity": 4})}, None, ecs, NOW)
    assert ecs.updates == [] and json.loads(response["body"]) == {"desiredCapacity": 3}
    ecs.counts.update({f"shard-3-{r}": 0 for r in "abc"})  # the other way round
    ecs.counts.update({f"shard-2-{r}": 0 for r in "abc"})
    ecs.started.update(started_ago(10, 1))
    assert agent(ecs, "check")["reason"] == "cooldown"
