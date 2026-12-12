"""Scaling endpoint behind API Gateway: the Lambda function for `GET` (ADR-0014).

Application Auto Scaling calls `GET /scalableTargetDimensions/{id}` and reads how many
shards are wanted and how many are in the ring.
"""

import json
import os
import urllib.request
from datetime import UTC, datetime

REPLICAS = ("a", "b", "c")  # services shard-<id>-a (leader), -b, -c (followers)


def shard_services(ecs, cluster: str, shard_id: str) -> list[dict]:
    names = [f"shard-{shard_id}-{replica}" for replica in REPLICAS]
    return ecs.describe_services(cluster=cluster, services=names)["services"]


def is_running(services: list[dict]) -> bool:
    return len(services) == len(REPLICAS) and all(s["desiredCount"] == 1 for s in services)


def desired_capacity(ecs, cluster: str, shard_ids: list[str]) -> int:
    """The number of shards whose three services have the desired count 1."""
    return sum(is_running(shard_services(ecs, cluster, i)) for i in shard_ids)


def actual_capacity(coordinator_url: str) -> int:
    """The number of shards that have joined the ring."""
    with urllib.request.urlopen(f"{coordinator_url}/get-shards", timeout=5) as response:
        return len(json.load(response)["shards"])


def scaling_status(desired: int, actual: int) -> str:
    return "Successful" if desired == actual else "InProgress"


def ecs_client():
    import boto3  # in the Lambda runtime; a test passes its own client

    return boto3.client("ecs")


def get_handler(event, context, ecs=None, actual=actual_capacity):
    ecs = ecs or ecs_client()
    resource_id = event["pathParameters"]["id"]
    desired = desired_capacity(ecs, os.environ["CLUSTER"], os.environ["SHARD_IDS"].split(","))
    joined = actual(os.environ["COORDINATOR_URL"])
    body = {
        "actualCapacity": joined,
        "desiredCapacity": desired,
        "dimensionName": resource_id,
        "resourceName": resource_id,
        "scalingStatus": scaling_status(desired, joined),
        "version": "1.0",
    }
    return {"statusCode": 200, "body": json.dumps(body)}


def started_at(services: list[dict]) -> datetime | None:
    """Time of the newest "has started N tasks" ECS event of the services, if one is listed.

    ponytail: a restart of a failed task counts as well, so the cooldown also follows it.
    ECS keeps only the latest events of a service, so an old start is not found (no cooldown).
    The text of the event is to be checked on the deployed stack (task 3.4).
    """
    times = [
        e["createdAt"]
        for s in services
        for e in s.get("events", [])
        if "has started" in e["message"]
    ]
    return max(times, default=None)


def shard_state(ecs, cluster: str, shard_ids: list[str]) -> tuple[int, datetime | None]:
    """The number of running shards and the time of the last add (see `started_at`)."""
    running, starts = 0, []
    for shard_id in shard_ids:
        services = shard_services(ecs, cluster, shard_id)
        if is_running(services):
            running += 1
            starts.append(started_at(services))
    return running, max((t for t in starts if t), default=None)


def check(action: str, running: int, maximum: int, last_add, now, cooldown: int) -> str | None:
    """The executor check of an action: None if it is allowed, else the reason to refuse.

    Used by `PATCH` and by the entry of the ops agent, so both share the maximum and the
    cooldown. The minimum is only about removing a shard, which is always refused.
    """
    if action != "add_shard":
        return f"{action} is not supported"
    if running >= maximum:
        return "maximum number of shards"
    if last_add and (now - last_add).total_seconds() < cooldown:
        return "cooldown"
    return None


def add_shard(ecs, cluster: str, shard_ids: list[str]) -> bool:
    """Start the next shard: the desired count of its three services goes from 0 to 1."""
    for shard_id in shard_ids:
        services = shard_services(ecs, cluster, shard_id)
        if not is_running(services):  # also finishes a shard that was started halfway
            for service in services:
                if service["desiredCount"] != 1:
                    ecs.update_service(
                        cluster=cluster, service=service["serviceName"], desiredCount=1
                    )
            return True
    return False


def patch_handler(event, context, ecs=None, now=None):
    """Application Auto Scaling asks for `desiredCapacity`: add one shard if the check allows.

    A refused or repeated call changes nothing and returns the current capacity, so the
    scalable target does not wait for a shard that will not come.
    """
    ecs = ecs or ecs_client()
    now = now or datetime.now(UTC)
    wanted = json.loads(event["body"])["desiredCapacity"]
    cluster, shard_ids = os.environ["CLUSTER"], os.environ["SHARD_IDS"].split(",")
    maximum = int(os.environ["MAX_CAPACITY"])
    running, last_add = shard_state(ecs, cluster, shard_ids)
    cooldown = int(os.environ["COOLDOWN"])
    if (
        running < wanted <= maximum
        and check("add_shard", running, maximum, last_add, now, cooldown) is None
    ):
        running += add_shard(ecs, cluster, shard_ids)
    return {"statusCode": 200, "body": json.dumps({"desiredCapacity": running})}


def agent_handler(event, context, ecs=None, now=None):
    """Entry of the ops agent. `mode` is "check" (before the approval) or "run" (after it).

    `run` checks again, and runs only the action that `check` accepted: `checked` is the
    action from the check state, `action` the one from the history file.
    """
    ecs = ecs or ecs_client()
    now = now or datetime.now(UTC)
    action = event["action"]
    if event["mode"] == "run" and action != event["checked"]:
        return {"ok": False, "reason": "not the action that was checked"}
    cluster, shard_ids = os.environ["CLUSTER"], os.environ["SHARD_IDS"].split(",")
    running, last_add = shard_state(ecs, cluster, shard_ids)
    reason = check(
        action, running, int(os.environ["MAX_CAPACITY"]), last_add, now, int(os.environ["COOLDOWN"])
    )
    if reason is None and event["mode"] == "run":
        add_shard(ecs, cluster, shard_ids)
    return {"ok": reason is None, "reason": reason, "action": action}
