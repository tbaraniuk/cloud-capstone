from datetime import UTC, datetime, timedelta

from capstone.ops_agent import tools

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FakeCloudWatch:
    def get_metric_data(self, **kwargs):
        self.asked = kwargs
        return {
            "MetricDataResults": [
                {
                    "Timestamps": [NOW - timedelta(minutes=2), NOW - timedelta(minutes=1)],
                    "Values": [310.04, 620.55],
                }
                for _ in kwargs["MetricDataQueries"]
            ]
        }

    def describe_alarms(self):
        return {"MetricAlarms": [{"AlarmName": "p99", "StateValue": "OK", "Threshold": 500.0}]}


class FakeEcs:
    def __init__(self, desired=None):
        self.desired = desired or {"1": 1, "2": 1, "3": 0}

    def list_services(self, **kwargs):
        return {
            "serviceArns": [
                "arn:x:service/c/shard-1-a",
                "arn:x:service/c/capstone-CoordinatorService-AB",
            ]
        }

    def describe_services(self, cluster, services):
        shard_id = services[0].split("-")[1]
        count = self.desired[shard_id]
        started = [{"message": "has started 1 tasks", "createdAt": NOW}] if count else []
        return {
            "services": [
                {"serviceName": n, "desiredCount": count, "runningCount": count, "events": started}
                for n in services
            ]
        }


class FakeAutoscaling:
    def describe_scaling_activities(self, **kwargs):
        return {
            "ScalingActivities": [
                {
                    "StartTime": NOW,
                    "StatusCode": "Successful",
                    "Description": "Setting capacity to 2",
                    "Cause": "alarm",
                }
            ]
        }


def queries(cloudwatch):
    return [q["MetricStat"] for q in cloudwatch.asked["MetricDataQueries"]]


def test_coordinator_p99():
    cw = FakeCloudWatch()
    assert tools.get_metrics(cw, FakeEcs(), "c", "p99", 5, now=NOW) == {
        "coordinator": [["2026-01-01T11:58:00+00:00", 310.0], ["2026-01-01T11:59:00+00:00", 620.5]]
    }
    (stat,) = queries(cw)
    assert stat["Stat"] == "p99" and stat["Metric"]["MetricName"] == "Latency"
    assert {d["Name"]: d["Value"] for d in stat["Metric"]["Dimensions"]} == {
        "role": "coordinator",
        "shard": "-",
    }


def test_shard_p99_takes_the_leader_for_both_spellings():
    for shard in ("1", "shard-1"):
        cw = FakeCloudWatch()
        assert list(tools.get_metrics(cw, FakeEcs(), "c", "p99", 5, shard, NOW)) == ["shard-1"]
        dims = {d["Name"]: d["Value"] for d in queries(cw)[0]["Metric"]["Dimensions"]}
        assert dims == {"role": "leader", "shard": "shard-1"}


def test_cpu_of_coordinator_and_of_a_shard():
    cw = FakeCloudWatch()
    assert list(tools.get_metrics(cw, FakeEcs(), "c", "cpu", 5, now=NOW)) == [
        "capstone-CoordinatorService-AB"
    ]
    assert list(tools.get_metrics(cw, FakeEcs(), "c", "cpu", 5, "2", NOW)) == [
        "shard-2-a",
        "shard-2-b",
        "shard-2-c",
    ]
    assert {q["Stat"] for q in queries(cw)} == {"Maximum"}


def test_window_is_capped_and_unknown_metric_is_an_error_for_the_model():
    cw = FakeCloudWatch()
    tools.get_metrics(cw, FakeEcs(), "c", "p99", 600, now=NOW)
    assert (cw.asked["EndTime"] - cw.asked["StartTime"]).total_seconds() == 3600
    assert "error" in tools.get_metrics(cw, FakeEcs(), "c", "rows", 5, now=NOW)


def test_shard_state_lists_counts_and_the_scaling_action():
    state = tools.get_shard_state(FakeEcs(), FakeAutoscaling(), "c", ["1", "2", "3"])
    assert state["shards"]["shard-1"] == {"desired": 3, "running": 3}
    assert state["shards"]["shard-3"] == {"desired": 0, "running": 0}
    assert state["last_add"] == NOW.isoformat()
    assert state["scaling_actions"][0]["status"] == "Successful"


def test_alarms_have_state_and_threshold():
    assert tools.get_alarms(FakeCloudWatch()) == [
        {"name": "p99", "state": "OK", "threshold": 500.0}
    ]
