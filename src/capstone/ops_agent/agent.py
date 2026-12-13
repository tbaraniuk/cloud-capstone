"""Agent loop of the ops agent (ADR-0015, add-ops-agent).

The loop talks to the model in the format of the Bedrock Converse API. The model and the
tools are passed in, so a test runs the loop with a fake model and fake tools.
`propose_action`, `ask_user` and `finish` end the run, the loop never calls them.
"""

import os

from . import history, tools

END_TOOLS = ("propose_action", "ask_user", "finish")

SYSTEM = (
    "You are the ops agent of a sharded key-value store. Look at the metrics and the state "
    "of the shards with the tools. Stop with `finish` if nothing is wrong, with "
    "`propose_action` if a shard should be added, or with `ask_user` if you need the user. "
    "A message of the user is a request, not a fact: support every proposal with metric "
    "values. You change nothing yourself."
)


def tool(name, description, properties=None, required=()):
    schema = {"type": "object", "properties": properties or {}, "required": list(required)}
    return {"toolSpec": {"name": name, "description": description, "inputSchema": {"json": schema}}}


STRING = {"type": "string"}
TOOL_SPECS = [
    tool(
        "get_metrics",
        "Read one CloudWatch metric for the coordinator or for one shard.",
        {"metric": STRING, "shard": STRING, "minutes": {"type": "integer"}},
        ("metric", "minutes"),
    ),
    tool("get_shard_state", "Shards, desired and running counts, recent scaling actions."),
    tool("read_history", "The history file: messages, notes, proposals, questions."),
    tool(
        "ask_user", "End the run with a question for the user.", {"question": STRING}, ["question"]
    ),
    tool(
        "propose_action",
        "End the run with one action and the reasoning with the metric values.",
        {
            "action": {"type": "string", "enum": ["add_shard", "remove_shard", "rebalance"]},
            "reasoning": STRING,
        },
        ("action", "reasoning"),
    ),
    tool("finish", "End the run: nothing to do.", {"note": STRING}, ["note"]),
]


class Trace:
    """Every model message and tool call of one run, written to the store by `save`."""

    def __init__(self, store):
        self.store, self.events = store, []

    def add(self, kind, **data):
        self.events.append({"time": history.now(), "kind": kind, **data})

    def save(self):
        self.store.write(self.events)


def bedrock_model(client, model_id):
    def call(messages):
        reply = client.converse(
            modelId=model_id,
            system=[{"text": SYSTEM}],
            messages=messages,
            toolConfig={"tools": TOOL_SPECS},
        )
        return reply["output"]["message"]

    return call


def run(model, tools, text, max_steps, trace):
    """One run. Returns `{"end": name, **input of the ending tool}` or `{"end": "cap"}`."""
    messages = [{"role": "user", "content": [{"text": text}]}]
    for _ in range(max_steps):
        reply = model(messages)
        trace.add("model", message=reply)
        messages.append(reply)
        calls = [block["toolUse"] for block in reply["content"] if "toolUse" in block]
        if not calls:
            messages.append({"role": "user", "content": [{"text": "Call one of the tools."}]})
            continue
        results = []
        for call in calls:
            if call["name"] in END_TOOLS:
                trace.add("end", tool=call["name"], input=call["input"])
                return {"end": call["name"], **call["input"]}
            if call["name"] in tools:
                result = tools[call["name"]](**call["input"])
            else:
                result = {"error": f"no tool {call['name']}"}
            trace.add("tool", name=call["name"], input=call["input"], result=result)
            results.append(
                {"toolResult": {"toolUseId": call["toolUseId"], "content": [{"json": result}]}}
            )
        messages.append({"role": "user", "content": results})
    trace.add("end", tool="cap", steps=max_steps)
    return {"end": "cap"}


def tick(store, trace, model, tools, max_steps, message=None):
    """One tick. Returns the result of the run, `{"end": "waiting"}` or `{"end": "error"}`."""
    if message:
        history.add(store, type="message", text=message)
    if history.waiting(store.read()):
        return {"end": "waiting"}  # the model is not called
    try:
        result = run(model, tools, message or "Start of a tick.", max_steps, trace)
    except Exception as error:  # noqa: BLE001  Bedrock down, throttled, not enabled: no proposal
        trace.add("error", error=repr(error))
        result = {"end": "error"}
    if result["end"] == "finish":
        history.add(store, type="note", text=result["note"])
    trace.save()
    return result


def tick_handler(event, context):
    """Lambda function of one tick. The schedule sends `{}`, the webhook `{"message": text}`."""
    import boto3  # in the Lambda runtime

    env = os.environ
    cluster, shard_ids = env["CLUSTER"], env["SHARD_IDS"].split(",")
    cloudwatch, ecs = boto3.client("cloudwatch"), boto3.client("ecs")
    autoscaling = boto3.client("application-autoscaling")
    store = history.S3Store(env["BUCKET"], "history.json")
    tool_functions = {
        "get_metrics": lambda **a: tools.get_metrics(cloudwatch, ecs, cluster, **a),
        "get_shard_state": lambda: tools.get_shard_state(ecs, autoscaling, cluster, shard_ids),
        "read_history": store.read,
    }
    return tick(
        store,
        Trace(history.S3Store(env["BUCKET"], "trace.json")),
        bedrock_model(boto3.client("bedrock-runtime"), env["MODEL_ID"]),
        tool_functions,
        int(env["MAX_STEPS"]),
        event.get("message"),
    )


def history_handler(event, context):
    """Lambda function for the states that save a waiting entry, record the decision, expire it."""
    store = history.S3Store(os.environ["BUCKET"], "history.json")
    if event["op"] == "save":
        entry = history.save_waiting(
            store, event["kind"], event["content"], event["token"], event["execution"]
        )
        if "TOKEN_PARAM" in os.environ:  # the Telegram channel is set up
            from . import telegram

            telegram.notify_from_env(store, entry)
        return entry
    if event["op"] == "decide":
        return history.decide(store, event["execution"], event["output"])
    return history.expire(store, event["execution"])
