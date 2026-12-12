"""History file of the ops agent (ADR-0015, add-ops-agent).

`history.json` holds `{"entries": [...]}`: messages of the user, notes of `finish`,
proposals, questions. A proposal or a question that waits for the user has
`status: "waiting"` and the `task_token` of Step Functions. S3 has no append, so every
change is read, change, write (two writers at the same time can lose an entry).
"""

import json
import pathlib
import uuid
from datetime import UTC, datetime


class LocalStore:
    """A JSON file on disk, for a laptop and for tests."""

    def __init__(self, path):
        self.path = pathlib.Path(path)

    def read(self):
        return json.loads(self.path.read_text()) if self.path.exists() else {"entries": []}

    def write(self, data):
        self.path.write_text(json.dumps(data, indent=2))


class S3Store:
    """One S3 object. A test passes its own client."""

    def __init__(self, bucket, key, s3=None):
        if s3 is None:
            import boto3  # in the Lambda runtime

            s3 = boto3.client("s3")
        self.bucket, self.key, self.s3 = bucket, key, s3

    def read(self):
        try:
            body = self.s3.get_object(Bucket=self.bucket, Key=self.key)["Body"].read()
        except self.s3.exceptions.NoSuchKey:
            return {"entries": []}
        return json.loads(body)

    def write(self, data):
        self.s3.put_object(Bucket=self.bucket, Key=self.key, Body=json.dumps(data, indent=2))


def now():
    return datetime.now(UTC).isoformat()


def waiting(data):
    """The entry that waits for the user, or None."""
    return next((e for e in data["entries"] if e.get("status") == "waiting"), None)


def add(store, **entry):
    data = store.read()
    entry = {"id": uuid.uuid4().hex[:8], "time": now(), **entry}
    data["entries"].append(entry)
    store.write(data)
    return entry


def update(store, entry_id, **changes):
    """Change the fields of one entry; the other entries stay as they are."""
    data = store.read()
    entry = next(e for e in data["entries"] if e["id"] == entry_id)
    entry.update(changes)
    store.write(data)
    return entry


def _by_execution(data, execution):
    return next(
        e for e in data["entries"] if e.get("execution") == execution and e.get("task_token")
    )


def save_waiting(store, kind, content, token, execution):
    """A proposal or a question that waits. `content` is the input of the tool.

    Step Functions does not give the token to the states after the wait, so the entry is
    found later by the id of the execution.
    """
    return add(store, type=kind, status="waiting", task_token=token, execution=execution, **content)


def decide(store, execution, output):
    """Record what the user returned with the token: `decision` or `answer`."""
    entry = _by_execution(store.read(), execution)
    if "decision" in output:
        changes = {"status": {"approve": "approved", "reject": "rejected"}[output["decision"]]}
    else:
        changes = {"status": "answered", "answer": output["answer"]}
    return update(store, entry["id"], task_token=None, decided=now(), **changes)


def expire(store, execution):
    entry = _by_execution(store.read(), execution)
    return update(store, entry["id"], task_token=None, status="expired")
