"""The executor of the ops agent: the one function that adds or removes a shard (ADR-0015)."""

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


def ecs_client():
    import boto3  # in the Lambda runtime; a test passes its own client

    return boto3.client("ecs")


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
# CloudWatch alarms (monitoring.yaml) that start an action when they go to ALARM.
ALARM_ACTIONS = {
    "capstone-coordinator-p99-latency": "add_shard",
    "capstone-coordinator-p99-quiet": "remove_shard",
}


def alarm_action(event) -> str | None:
    """The action of an SNS message of a CloudWatch alarm, or None if the message is to be ignored:
    another alarm of the topic, or the state OK (the alarm went back, nothing to do)."""
    alarm = json.loads(event["Records"][0]["Sns"]["Message"])
    if alarm.get("NewStateValue") != "ALARM":
        return None
    return ALARM_ACTIONS.get(alarm.get("AlarmName"))


def check(action: str, running: int, maximum: int, minimum: int, last_add, now, cooldown: int):
    """The check of the executor: None if the action is allowed, else the reason to refuse.

    The maximum, the minimum and the cooldown are checked here, whatever the model or the
    user said.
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


def executor_handler(event, context, ecs=None, now=None, leave=coordinator_leave, send=None):
    """The executor function. Two inputs: the webhook invokes it with `{"action", "chat_id"}` (an
    approved button), and SNS with the message of an alarm (the chat is NOTIFY_CHAT_ID). The result
    goes to the chat. An SNS message that asks for nothing is ignored. `check` is the same for both."""
    if "Records" in event:
        action = alarm_action(event)
        if action is None:
            return {"ok": False, "reason": "ignored"}
        chat_id = int(os.environ["NOTIFY_CHAT_ID"])
    else:
        action, chat_id = event["action"], event["chat_id"]
    ecs = ecs or ecs_client()
    now = now or datetime.now(UTC)
    result = execute(ecs, action, now, leave)
    try:
        (send or telegram_send())(chat_id, message(now, result))
    except Exception:
        logging.getLogger(__name__).exception("telegram send failed")
    return result
