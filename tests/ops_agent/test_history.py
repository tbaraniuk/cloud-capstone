import json

import pytest

from capstone.ops_agent import history

HAND_WRITTEN = {
    "entries": [
        {"id": "m1", "type": "message", "text": "p99 is high"},
        {
            "id": "p1",
            "type": "proposal",
            "status": "waiting",
            "task_token": "T1",
            "execution": "E1",
        },
        {"id": "n1", "type": "note", "text": "all fine"},
    ]
}


class FakeS3:
    """One-object bucket with the two calls the store uses."""

    class exceptions:
        class NoSuchKey(Exception):
            pass

    def __init__(self, body=None):
        self.body = body

    def get_object(self, Bucket, Key):
        if self.body is None:
            raise self.exceptions.NoSuchKey
        return {"Body": type("Body", (), {"read": lambda _: self.body})()}

    def put_object(self, Bucket, Key, Body):
        self.body = Body


@pytest.fixture(params=["local", "s3"])
def store(request, tmp_path):
    if request.param == "local":
        path = tmp_path / "history.json"
        path.write_text(json.dumps(HAND_WRITTEN))
        return history.LocalStore(path)
    return history.S3Store("bucket", "history.json", FakeS3(json.dumps(HAND_WRITTEN)))


def test_history_written_by_hand_is_read_back(store):
    data = store.read()
    assert data == HAND_WRITTEN
    assert history.waiting(data)["id"] == "p1"


def test_missing_file_is_an_empty_history(tmp_path):
    assert history.LocalStore(tmp_path / "none.json").read() == {"entries": []}
    assert history.S3Store("b", "k", FakeS3()).read() == {"entries": []}


def test_update_changes_only_the_intended_entry(store):
    history.update(store, "n1", text="changed")
    entries = store.read()["entries"]
    assert entries[:2] == HAND_WRITTEN["entries"][:2]
    assert entries[2] == {"id": "n1", "type": "note", "text": "changed"}


def test_add_keeps_the_old_entries(store):
    new = history.add(store, type="message", text="hi")
    entries = store.read()["entries"]
    assert entries[:3] == HAND_WRITTEN["entries"]
    assert entries[3] == new


def test_approve_records_the_decision_and_clears_the_token(store):
    history.decide(store, "E1", {"decision": "approve"})
    entry = store.read()["entries"][1]
    assert (entry["status"], entry["task_token"]) == ("approved", None)
    assert history.waiting(store.read()) is None


def test_answer_is_saved_on_the_question(store):
    question = history.save_waiting(store, "question", {"question": "why?"}, "T2", "E2")
    history.decide(store, "E2", {"answer": "because"})
    entry = next(e for e in store.read()["entries"] if e["id"] == question["id"])
    assert (entry["status"], entry["answer"]) == ("answered", "because")


def test_expire_marks_the_entry_so_the_next_tick_is_free(store):
    history.expire(store, "E1")
    assert store.read()["entries"][1]["status"] == "expired"
    assert history.waiting(store.read()) is None
