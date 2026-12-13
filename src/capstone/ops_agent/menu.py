"""Menu of the Telegram bot (add-ops-agent, section 6). A button only reads.

Shards, Metrics and Scaling actions run the code of the snapshot of the agent.
"""

import json

BUTTONS = [
    ("Shards", "m:shards"),
    ("Metrics", "m:metrics"),
    ("Scaling actions", "m:actions"),
]
METRICS_MINUTES = 15


def _dump(value):
    return json.dumps(value, indent=1)


def _metrics(data):
    """One line per series: `p99 coordinator: 14:01=140 14:02=142 ...` (UTC)."""
    return "\n".join(
        f"{metric} {label}: " + " ".join(f"{t[11:16]}={v:g}" for t, v in points)
        for metric, series in data.items()
        for label, points in series.items()
    )


def text(kind, shard_state, metrics):
    """The text for the `m:<kind>` button. `shard_state` and `metrics` are the tools of the agent."""
    if kind == "shards":
        state = shard_state()
        return _dump({"shards": state["shards"], "last_add": state["last_add"]})
    if kind == "actions":
        return _dump(shard_state()["scaling_actions"])
    if kind == "metrics":
        return _metrics({m: metrics(metric=m, minutes=METRICS_MINUTES) for m in ("p99", "cpu")})
    return "Unknown button."
