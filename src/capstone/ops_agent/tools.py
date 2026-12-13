"""Tools of the ops agent that read CloudWatch, ECS and Application Auto Scaling.

They change nothing (the agent role has no `ecs:UpdateService`). The clients are passed in,
so a test uses fakes.
"""

from datetime import UTC, datetime, timedelta

from .. import scaling

MAX_MINUTES = 60  # one value per minute, so a reply stays small for the model


def coordinator_service(ecs, cluster):
    """Name of the coordinator service. CloudFormation generates it, so it is looked up.

    ponytail: matches "CoordinatorService" in the name (task 2.5: check on the deployed stack).
    """
    arns = ecs.list_services(cluster=cluster, maxResults=100)["serviceArns"]
    return next(arn.split("/")[-1] for arn in arns if "CoordinatorService" in arn)


def get_metrics(cloudwatch, ecs, cluster, metric, minutes, shard=None, now=None):
    """`p99` (ms, Capstone/Latency) or `cpu` (%, maximum per minute, AWS/ECS), one `[time, value]` a minute.

    Without `shard` it is the coordinator, with `shard` ("shard-1" or "1") the leader's p99,
    or the CPU of each of the three services of the shard. Oldest value first. A minute without data is missing, so the gap shows in the times.
    """
    if metric not in ("p99", "cpu"):
        return {"error": f"unknown metric {metric}, use p99 or cpu"}
    now = now or datetime.now(UTC)
    minutes = min(minutes, MAX_MINUTES)
    shard_id = shard.removeprefix("shard-") if shard else None
    if metric == "p99":
        name = f"shard-{shard_id}" if shard else "coordinator"
        dimensions = (
            {"role": "leader", "shard": name} if shard else {"role": "coordinator", "shard": "-"}
        )
        queries = {name: ("Capstone", "Latency", dimensions, "p99")}
    else:
        services = (
            [f"shard-{shard_id}-{r}" for r in scaling.REPLICAS]
            if shard
            else [coordinator_service(ecs, cluster)]
        )
        queries = {
            s: ("AWS/ECS", "CPUUtilization", {"ClusterName": cluster, "ServiceName": s}, "Maximum")
            for s in services
        }
    reply = cloudwatch.get_metric_data(
        MetricDataQueries=[
            {
                "Id": f"q{i}",
                "MetricStat": {
                    "Metric": {
                        "Namespace": namespace,
                        "MetricName": metric_name,
                        "Dimensions": [{"Name": k, "Value": v} for k, v in dimensions.items()],
                    },
                    "Period": 60,
                    "Stat": stat,
                },
            }
            for i, (namespace, metric_name, dimensions, stat) in enumerate(queries.values())
        ],
        StartTime=now - timedelta(minutes=minutes),
        EndTime=now,
        ScanBy="TimestampAscending",
    )
    return {
        label: [
            [t.isoformat(), round(v, 1)]
            for t, v in zip(result["Timestamps"], result["Values"], strict=True)
        ]
        for label, result in zip(queries, reply["MetricDataResults"], strict=True)
    }


def get_alarms(cloudwatch):
    """State and threshold of every alarm."""
    return [
        {"name": a["AlarmName"], "state": a["StateValue"], "threshold": a["Threshold"]}
        for a in cloudwatch.describe_alarms()["MetricAlarms"]
    ]


def get_shard_state(ecs, autoscaling, cluster, shard_ids):
    """Desired and running tasks per shard (3 each when it runs), the last add or removal, and the last
    five scaling actions of Application Auto Scaling (it does not list adds of this agent)."""
    shards, starts = {}, []
    for shard_id in shard_ids:
        services = scaling.shard_services(ecs, cluster, shard_id)
        shards[f"shard-{shard_id}"] = {
            "desired": sum(s["desiredCount"] for s in services),
            "running": sum(s["runningCount"] for s in services),
        }
        starts.append(scaling.started_at(services))
    last_add = max((t for t in starts if t), default=None)
    activities = autoscaling.describe_scaling_activities(
        ServiceNamespace="custom-resource", MaxResults=5
    )["ScalingActivities"]
    return {
        "shards": shards,
        "last_add": last_add.isoformat() if last_add else None,
        "scaling_actions": [
            {
                "time": a["StartTime"].isoformat(),
                "status": a["StatusCode"],
                "description": a["Description"],
                "cause": a["Cause"],
            }
            for a in activities
        ],
    }
