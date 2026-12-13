"""Scaling endpoint behind API Gateway: the Lambda function for `GET` (ADR-0014).

Application Auto Scaling calls `GET /scalableTargetDimensions/{id}` and reads how many
shards are wanted and how many are in the ring.
"""

import json
import logging
import os
import urllib.request
from datetime import UTC, datetime

LEAVE_TIMEOUT = 270  # seconds, shorter than the timeout of the function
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
    """Time of the newest "has started" or "has stopped" ECS event of the services, if one is listed.

    A start is an add, a stop is a removal, so both count in the cooldown.
    ponytail: a restart of a failed task counts as well, so the cooldown also follows it.
    ECS keeps only the latest events of a service, so an old change is not found (no cooldown).
    The text of the events is to be checked on the deployed stack (task 3.4).
    """
    times = [
        e["createdAt"]
        for s in services
        for e in s.get("events", [])
        if "has started" in e["message"] or "has stopped" in e["message"]
    ]
    return max(times, default=None)


def shard_state(ecs, cluster: str, shard_ids: list[str]) -> tuple[int, datetime | None]:
    """The number of running shards and the time of the last add or removal (see `started_at`).

    The events of a stopped shard are read too: its stop is the last removal.
    """
    running, changes = 0, []
    for shard_id in shard_ids:
        services = shard_services(ecs, cluster, shard_id)
        running += is_running(services)
        changes.append(started_at(services))
    return running, max((t for t in changes if t), default=None)


ACTIONS = ("add_shard", "remove_shard")


def check(action: str, running: int, maximum: int, minimum: int, last_add, now, cooldown: int):
    """The check of the executor: None if the action is allowed, else the reason to refuse.

    Used for `PATCH` and for the button of the ops agent, so both share the maximum, the
    minimum and the cooldown.
    """
    if action not in ACTIONS:
        return f"{action} is not supported"
    if action == "add_shard" and running >= maximum:
        return "maximum number of shards"
    if action == "remove_shard" and running <= minimum:
        return "minimum number of shards"
    if last_add and (now - last_add).total_seconds() < cooldown:
        return "cooldown"
    return None


def add_shard(ecs, cluster: str, shard_ids: list[str]) -> str | None:
    """Start the next shard: the desired count of its three services goes from 0 to 1.
    Returns the id of the shard, or None when every shard runs."""
    for shard_id in shard_ids:
        services = shard_services(ecs, cluster, shard_id)
        if not is_running(services):  # also finishes a shard that was started halfway
            for service in services:
                if service["desiredCount"] != 1:
                    ecs.update_service(
                        cluster=cluster, service=service["serviceName"], desiredCount=1
                    )
            return shard_id
    return None


def remove_shard(ecs, cluster: str, shard_ids: list[str], leave) -> str | None:
    """Take out the highest running shard. `leave(name)` moves its keys and raises OSError if it
    can not; the services stop only after it returned. Returns the id, or None if none runs."""
    running = [i for i in shard_ids if is_running(shard_services(ecs, cluster, i))]
    if not running:
        return None
    shard_id = max(running, key=int)
    leave(f"shard-{shard_id}")
    for service in shard_services(ecs, cluster, shard_id):
        ecs.update_service(cluster=cluster, service=service["serviceName"], desiredCount=0)
    return shard_id


def coordinator_leave(name: str) -> None:
    """Ask the coordinator to move the keys of the shard. A removal can take minutes."""
    request = urllib.request.Request(
        f"{os.environ['COORDINATOR_URL']}/leave-shard",
        json.dumps({"name": name}).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=LEAVE_TIMEOUT):
        pass


def execute(ecs, action: str, now, leave=coordinator_leave) -> dict:
    """The executor: read the shards, check, do the action. The limits are in the environment."""
    env = os.environ
    cluster, shard_ids = env["CLUSTER"], env["SHARD_IDS"].split(",")
    maximum, minimum, cooldown = (
        int(env["MAX_CAPACITY"]),
        int(env["MIN_CAPACITY"]),
        int(env["COOLDOWN"]),
    )
    running, last_change = shard_state(ecs, cluster, shard_ids)
    reason = check(action, running, maximum, minimum, last_change, now, cooldown)
    if reason:
        return {"ok": False, "reason": reason, "running": running}
    try:
        if action == "add_shard":
            shard = add_shard(ecs, cluster, shard_ids)
        else:
            shard = remove_shard(ecs, cluster, shard_ids, leave)
    except OSError:  # the coordinator did not move the keys: nothing was stopped
        return {"ok": False, "reason": "the keys could not be moved", "running": running}
    if shard is None:
        return {"ok": False, "reason": "no shard to change", "running": running}
    now_running = running + (1 if action == "add_shard" else -1)
    return {"ok": True, "action": action, "shard": shard, "running": now_running}


def message(now, result: dict) -> str:
    """The text for the chat: the time, then one line."""
    env = os.environ
    if not result["ok"]:
        line = f"Refused: {result['reason']}."
    else:
        done = "added" if result["action"] == "add_shard" else "removed"
        line = (
            f"Shard {result['shard']} {done}. {result['running']} of {env['MAX_CAPACITY']} "
            f"shards run. Cooldown {env['COOLDOWN']} s."
        )
    return f"{now:%H:%M} UTC\n{line}"


def telegram_send():
    """`send(chat_id, text)` with the real bot. The token is read when it is needed."""
    import boto3  # in the Lambda runtime

    from .ops_agent import telegram

    token = telegram._param(boto3.client("ssm"), os.environ["TOKEN_PARAM"])
    return telegram.Telegram(token).send


def patch_handler(event, context, ecs=None, now=None, leave=coordinator_leave, send=None):
    """The executor function. Two callers:

    - Application Auto Scaling sends `PATCH` with `desiredCapacity`. A number above the running
      shards adds one shard if the check allows it. A refused or other call changes nothing and
      returns the current capacity, so the scalable target does not wait for a shard that will
      not come. It never removes a shard.
    - The webhook invokes it with `{"action", "chat_id"}` (an approved button). The result goes
      to the chat.
    """
    ecs = ecs or ecs_client()
    now = now or datetime.now(UTC)
    if "action" in event:
        result = execute(ecs, event["action"], now, leave)
        try:
            (send or telegram_send())(event["chat_id"], message(now, result))
        except Exception:
            logging.getLogger(__name__).exception("telegram send failed")
        return result
    wanted = json.loads(event["body"])["desiredCapacity"]
    env = os.environ
    running, _ = shard_state(ecs, env["CLUSTER"], env["SHARD_IDS"].split(","))
    body = {"desiredCapacity": running}
    if running < wanted <= int(env["MAX_CAPACITY"]):
        result = execute(ecs, "add_shard", now, leave)
        body["desiredCapacity"] = result["running"]
        if not result["ok"]:
            body["reason"] = result["reason"]
    return {"statusCode": 200, "body": json.dumps(body)}
