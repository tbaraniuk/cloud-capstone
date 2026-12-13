"""Telegram channel of the ops agent (ADR-0015, add-ops-agent).

`handle` acts on one update of the webhook: the Approve button, a menu button, `/menu`, or text
(a message of the user, answered by a run of `AgentFunction`). The webhook can not call Bedrock
and can not change a service: it starts the agent function and invokes the executor (the scaling
function). `Telegram`, `invoke_agent` and `execute` are passed in, so a test uses fakes. A button
holds the action and the time after which it is not valid.
"""

import hmac
import json
import logging
import os
import urllib.request
from datetime import UTC, datetime

from . import menu as menu_module
from . import tools

LIMIT = 4096
log = logging.getLogger(__name__)


class Telegram:
    """The one call we use. `silent` sends the message without a notification."""

    def __init__(self, token):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"

    def send(self, chat_id, text, buttons=None, silent=False):
        body = {"chat_id": chat_id, "text": text[:LIMIT], "disable_notification": silent}
        if buttons:
            body["reply_markup"] = {
                "inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]
            }
        request = urllib.request.Request(
            self.url, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.load(reply)["result"]["message_id"]


def _approve(data, chat_id, now, tg, execute):
    """`a:<action>:<unix time>`: a button that is too old is refused here, else the executor is
    invoked. It decides on the state at that moment and writes the result to the chat."""
    _, action, until = data.split(":")
    if now.timestamp() > int(until):
        tg.send(chat_id, f"{now:%H:%M} UTC\nThe proposal is not valid any more.")
        return
    execute({"action": action, "chat_id": chat_id})


def _button(cb, tg, chat_id, menu, execute, now):
    kind, _, rest = cb["data"].partition(":")
    if kind == "m":
        tg.send(chat_id, menu(rest))
    elif kind == "a":
        _approve(cb["data"], chat_id, now, tg, execute)


def _text(msg, tg, chat_id, invoke_agent):
    text = msg.get("text", "")
    if text == "/menu":
        tg.send(chat_id, "Menu", menu_module.BUTTONS)
        return
    replied = msg.get("reply_to_message") or {}
    # only a message of the bot is a message of the agent
    reply_to = replied.get("text") if replied.get("from", {}).get("is_bot") else None
    invoke_agent({"message": text, "reply_to": reply_to})


def handle(update, tg, invoke_agent, execute, allowed, menu=None, now=None):
    """One update. The chat must be in `allowed`, otherwise nothing happens.
    `menu(kind)` returns the text of a menu button."""
    cb = update.get("callback_query")
    msg = cb["message"] if cb else update.get("message")
    if not msg or msg["chat"]["id"] not in allowed:
        return
    chat_id = msg["chat"]["id"]
    if cb:
        _button(cb, tg, chat_id, menu, execute, now or datetime.now(UTC))
    else:
        _text(msg, tg, chat_id, invoke_agent)


def webhook(event, tg, invoke_agent, execute, allowed, secret, menu=None, now=None):
    """The HTTP API event. Always 200, so Telegram does not repeat a request we ignore."""
    given = {k.lower(): v for k, v in event.get("headers", {}).items()}
    sent = given.get("x-telegram-bot-api-secret-token", "")
    if hmac.compare_digest(sent.encode(), secret.encode()):
        handle(json.loads(event["body"]), tg, invoke_agent, execute, allowed, menu, now)
    return {"statusCode": 200}


def _param(ssm, name):
    return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def _menu_from_env():
    """`menu(kind)` with the real clients."""
    import boto3  # in the Lambda runtime

    env = os.environ
    cluster, shard_ids = env["CLUSTER"], env["SHARD_IDS"].split(",")
    cloudwatch, ecs = boto3.client("cloudwatch"), boto3.client("ecs")
    autoscaling = boto3.client("application-autoscaling")
    return lambda kind: menu_module.text(
        kind,
        lambda: tools.get_shard_state(ecs, autoscaling, cluster, shard_ids),
        lambda **a: tools.get_metrics(cloudwatch, ecs, cluster, **a),
    )


def webhook_handler(event, context):
    import boto3  # in the Lambda runtime

    env = os.environ
    ssm, lambda_client = boto3.client("ssm"), boto3.client("lambda")

    def invoke(function):  # at once: Telegram waits for the answer of the webhook
        return lambda payload: lambda_client.invoke(
            FunctionName=function, InvocationType="Event", Payload=json.dumps(payload).encode()
        )

    return webhook(
        event,
        Telegram(_param(ssm, env["TOKEN_PARAM"])),
        invoke(env["AGENT_FUNCTION"]),
        invoke(env["EXECUTOR_FUNCTION"]),
        {int(c) for c in env["ALLOWED_CHAT_IDS"].split(",")},
        _param(ssm, env["SECRET_PARAM"]),
        _menu_from_env(),
    )
