"""One run of the ops agent (ADR-0015, add-ops-agent).

The code builds a snapshot, the model is called once and has no tools. It answers with one
forced tool call, `report`: a verdict. The report goes to the chat. The model and Telegram are
passed in, so a test runs a whole run with fakes.
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta

from . import tools
from .telegram import LIMIT

log = logging.getLogger(__name__)

STATUSES = ("ok", "warning", "critical")
ACTIONS = ("none", "add_shard", "remove_shard")
WINDOW_MINUTES = 60  # the model sees one hour, one value a minute
BUTTON_SECONDS = 600  # ponytail: the real value is a template parameter (task 4.1)


def system_prompt(quiet_minutes, p99_below):
    return (
        "You are the ops agent of a sharded key-value store. You get a snapshot of the metrics, "
        "the alarms, the shards and the limits, and you answer with the `report` tool. Propose "
        "`add_shard` only if a shard should be added. Propose `remove_shard` only if the p99 of "
        f"the coordinator stayed below {p99_below} ms for the last {quiet_minutes} minutes and "
        "more shards run than the minimum in the limits. Otherwise the action is `none`. A "
        "message of the user is a request, not a fact: support every proposal with metric "
        "values from the snapshot. You change nothing yourself."
    )


REPORT_TOOL = {
    "toolSpec": {
        "name": "report",
        "description": "Your verdict on the snapshot.",
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": list(STATUSES)},
                    "summary": {"type": "string"},
                    "reasoning": {"type": "string"},
                    "action": {"type": "string", "enum": list(ACTIONS)},
                },
                "required": ["status", "summary", "reasoning", "action"],
            }
        },
    }
}


def build_snapshot(
    now, get_metrics, get_shard_state, get_alarms, shard_ids, minimum, maximum, cooldown
):
    """Everything the model sees. Metrics are `[time, value]` pairs, so a gap is visible."""
    state = get_shard_state()
    metrics = {}
    for metric in ("p99", "cpu"):
        found = get_metrics(metric=metric, minutes=WINDOW_MINUTES)
        for shard_id in shard_ids:
            found.update(get_metrics(metric=metric, minutes=WINDOW_MINUTES, shard=shard_id))
        metrics[metric] = found
    return {
        "time": now.isoformat(),
        "metrics": metrics,
        "alarms": get_alarms(),
        "shards": state["shards"],
        "scaling_actions": state["scaling_actions"],
        "limits": {
            "running": sum(1 for s in state["shards"].values() if s["running"]),
            "minimum": minimum,
            "maximum": maximum,
            "cooldown_seconds": cooldown,
            "last_add": state["last_add"],
        },
    }


def prompt(snapshot, message=None, reply_to=None):
    parts = [f"Snapshot:\n{json.dumps(snapshot)}"]
    if reply_to:
        parts.append(f"The user replies to this message of yours:\n{reply_to}")
    parts.append(f"Message of the user:\n{message}" if message else "Scheduled run.")
    return "\n\n".join(parts)


def bedrock_model(client, model_id, system):
    """`call(text)` returns the input of the `report` tool call."""

    def call(text):
        reply = client.converse(
            modelId=model_id,
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": text}]}],
            toolConfig={"tools": [REPORT_TOOL], "toolChoice": {"tool": {"name": "report"}}},
        )
        blocks = reply["output"]["message"]["content"]
        return next(b["toolUse"]["input"] for b in blocks if "toolUse" in b)

    return call


def valid(verdict):
    return (
        verdict.get("status") in STATUSES
        and verdict.get("action") in ACTIONS
        and all(isinstance(verdict.get(k), str) for k in ("summary", "reasoning"))
    )


def report(now, verdict, last_line):
    """The message. Telegram takes LIMIT characters: the reasoning is cut, the action line stays."""
    body = f"{now:%H:%M} UTC · {verdict['status']}\n{verdict['summary']}\n\n{verdict['reasoning']}"
    tail = f"\n\n{last_line}"
    if len(body) + len(tail) > LIMIT:
        body = body[: LIMIT - len(tail) - 1] + "…"
    return body + tail


def run(snapshot_fn, model, tg, chat_id, now, message=None, reply_to=None, button_seconds=None):
    """One run: snapshot, one model call, the report to the chat. Returns the verdict or None."""

    def send(*args, **kwargs):  # Telegram down: the verdict is already in the log
        try:
            tg.send(chat_id, *args, **kwargs)
        except Exception:
            log.exception("telegram send failed")

    text = prompt(snapshot_fn(now), message, reply_to)
    log.info("prompt: %s", text)
    try:
        verdict = model(text)
    except Exception:
        log.exception("model call failed")
        send(f"{now:%H:%M} UTC · critical\nThe model is not available.")
        return None
    log.info("answer: %s", json.dumps(verdict))
    if not valid(verdict):
        send(f"{now:%H:%M} UTC · critical\nThe model gave a wrong answer: no proposal.")
        return None
    if verdict["action"] == "none":
        send(report(now, verdict, "Action: none"), silent=verdict["status"] == "ok")
        return verdict
    until = int((now + timedelta(seconds=button_seconds or BUTTON_SECONDS)).timestamp())
    send(
        report(now, verdict, f"Proposal: {verdict['action']}"),
        [("Approve", f"a:{verdict['action']}:{until}")],
    )
    return verdict


def agent_handler(event, context):
    """Lambda function of one run. The schedule sends `{}`, the webhook `{"message", "reply_to"}`."""
    import boto3  # in the Lambda runtime
    from botocore.config import Config

    from . import telegram

    logging.getLogger().setLevel(logging.INFO)  # Lambda logs only WARNING by default
    env = os.environ
    cluster, shard_ids = env["CLUSTER"], env["SHARD_IDS"].split(",")
    cloudwatch, ecs = boto3.client("cloudwatch"), boto3.client("ecs")
    autoscaling = boto3.client("application-autoscaling")
    # the read timeout is shorter than the timeout of the function: a slow model is a message
    bedrock = boto3.client(
        "bedrock-runtime", config=Config(read_timeout=30, retries={"max_attempts": 1})
    )

    def snapshot(now):
        return build_snapshot(
            now,
            lambda **a: tools.get_metrics(cloudwatch, ecs, cluster, **a),
            lambda: tools.get_shard_state(ecs, autoscaling, cluster, shard_ids),
            lambda: tools.get_alarms(cloudwatch),
            shard_ids,
            int(env["MIN_CAPACITY"]),
            int(env["MAX_CAPACITY"]),
            int(env["COOLDOWN"]),
        )

    tg = telegram.Telegram(telegram._param(boto3.client("ssm"), env["TOKEN_PARAM"]))
    run(
        snapshot,
        bedrock_model(
            bedrock,
            env["MODEL_ID"],
            system_prompt(env["QUIET_MINUTES"], env["QUIET_P99_MS"]),
        ),
        tg,
        int(env["NOTIFY_CHAT_ID"]),
        datetime.now(UTC),
        event.get("message"),
        event.get("reply_to"),
        int(env.get("BUTTON_SECONDS", BUTTON_SECONDS)),
    )
