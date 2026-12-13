"""Telegram channel of the ops agent (ADR-0015, add-ops-agent).

`notify` sends a waiting proposal or question to the chat. `handle` acts on one update of
the webhook: a button, a reply to a question, `/trace`, or text (a message of the user).
`Telegram`, `sfn` and `trace_text` are passed in, so a test uses fakes.
A button holds the id of the history entry, not the task token (the limit is 64 bytes).
"""

import hmac
import json
import logging
import os
import urllib.request

from . import history, tools
from . import menu as menu_module

LIMIT = 4096
log = logging.getLogger(__name__)


class Telegram:
    """The two calls we use. `send` returns the id of the message."""

    def __init__(self, token):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"

    def send(self, chat_id, text, buttons=None):
        body = {"chat_id": chat_id, "text": text[:LIMIT]}
        if buttons:
            body["reply_markup"] = {
                "inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]
            }
        request = urllib.request.Request(
            self.url, json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.load(reply)["result"]["message_id"]


def notify(store, tg, chat_id, entry):
    """Send a waiting entry to the chat. A failure of Telegram is logged and the entry stays."""
    try:
        if entry["type"] == "proposal":
            text = f"Proposal: {entry['action']}\n\n{entry['reasoning']}"
            buttons = [("Approve", f"a:{entry['id']}"), ("Reject", f"r:{entry['id']}")]
        else:
            text, buttons = f"Question: {entry['question']}\n\nReply to this message.", None
        message_id = tg.send(chat_id, text, buttons)
        history.update(store, entry["id"], message_id=message_id)
    except Exception:
        log.exception("telegram notify failed")


def notify_from_env(store, entry):
    """`notify` with the real Telegram. Also a failure to read the token leaves the entry saved."""
    try:
        import boto3  # in the Lambda runtime

        token = _param(boto3.client("ssm"), os.environ["TOKEN_PARAM"])
        notify(store, Telegram(token), int(os.environ["NOTIFY_CHAT_ID"]), entry)
    except Exception:
        log.exception("telegram notify failed")


def _succeed(sfn, token, output):
    """Return the token. A token that is already used or expired is done, not an error."""
    done = (
        sfn.exceptions.TaskDoesNotExist,
        sfn.exceptions.InvalidToken,
        sfn.exceptions.TaskTimedOut,
    )
    try:
        sfn.send_task_success(taskToken=token, output=json.dumps(output))
    except done:
        pass


def _button(cb, store, tg, sfn, chat_id, menu):
    action, entry_id = cb["data"].split(":")
    if action == "m":
        tg.send(chat_id, menu(entry_id))
        return
    entry = history.waiting(store.read())
    if not entry or entry["id"] != entry_id or entry["type"] != "proposal":
        tg.send(chat_id, "This proposal is not waiting any more.")
        return
    decision = {"a": "approve", "r": "reject"}[action]
    _succeed(sfn, entry["task_token"], {"decision": decision})
    tg.send(chat_id, f"Sent: {decision}.")


def _text(msg, store, tg, sfn, state_machine, trace_text, chat_id):
    text = msg.get("text", "")
    if text == "/menu":
        tg.send(chat_id, "Menu", menu_module.BUTTONS)
        return
    if text == "/trace":
        tg.send(chat_id, trace_text())
        return
    entry = history.waiting(store.read())
    reply_to = msg.get("reply_to_message", {}).get("message_id")
    if entry and entry["type"] == "question" and reply_to == entry.get("message_id"):
        _succeed(sfn, entry["task_token"], {"answer": text})
    else:
        sfn.start_execution(stateMachineArn=state_machine, input=json.dumps({"message": text}))


def handle(update, store, tg, sfn, state_machine, trace_text, allowed, menu=None):
    """One update. The chat must be in `allowed`, otherwise nothing happens.
    `menu(kind)` returns the text of a menu button."""
    cb = update.get("callback_query")
    msg = cb["message"] if cb else update.get("message")
    if not msg or msg["chat"]["id"] not in allowed:
        return
    chat_id = msg["chat"]["id"]
    if cb:
        _button(cb, store, tg, sfn, chat_id, menu)
    else:
        _text(msg, store, tg, sfn, state_machine, trace_text, chat_id)


def webhook(event, store, tg, sfn, state_machine, trace_text, allowed, secret, menu=None):
    """The HTTP API event. Always 200, so Telegram does not repeat a request we ignore."""
    given = {k.lower(): v for k, v in event.get("headers", {}).items()}
    sent = given.get("x-telegram-bot-api-secret-token", "")
    if hmac.compare_digest(sent.encode(), secret.encode()):
        handle(json.loads(event["body"]), store, tg, sfn, state_machine, trace_text, allowed, menu)
    return {"statusCode": 200}


def _param(ssm, name):
    return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def _menu_from_env(ssm):
    """`menu(kind)` with the real clients. The gateway client is made on the first use of Tables,
    so the secret is read only then, and it keeps its token while the container lives."""
    import boto3  # in the Lambda runtime

    env = os.environ
    cluster, shard_ids = env["CLUSTER"], env["SHARD_IDS"].split(",")
    cloudwatch, ecs = boto3.client("cloudwatch"), boto3.client("ecs")
    autoscaling = boto3.client("application-autoscaling")
    gateway = []

    def get_gateway():
        if not gateway:
            gateway.append(
                menu_module.Gateway(
                    env["TOKEN_URL"],
                    env["BOT_CLIENT_ID"],
                    _param(ssm, env["CLIENT_SECRET_PARAM"]),
                    env["BOT_SCOPE"],
                    env["GATEWAY_URL"],
                )
            )
        return gateway[0]

    return lambda kind: menu_module.text(
        kind,
        lambda: tools.get_shard_state(ecs, autoscaling, cluster, shard_ids),
        lambda **a: tools.get_metrics(cloudwatch, ecs, cluster, **a),
        get_gateway,
    )


def webhook_handler(event, context):
    import boto3  # in the Lambda runtime

    ssm = boto3.client("ssm")
    store = history.S3Store(os.environ["BUCKET"], "history.json")
    trace = history.S3Store(os.environ["BUCKET"], "trace.json")
    return webhook(
        event,
        store,
        Telegram(_param(ssm, os.environ["TOKEN_PARAM"])),
        boto3.client("stepfunctions"),
        os.environ["STATE_MACHINE_ARN"],
        lambda: json.dumps(trace.read(), indent=1)[-LIMIT:],
        {int(c) for c in os.environ["ALLOWED_CHAT_IDS"].split(",")},
        _param(ssm, os.environ["SECRET_PARAM"]),
        _menu_from_env(ssm),
    )
