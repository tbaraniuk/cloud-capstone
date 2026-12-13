import json

import pytest

from capstone.ops_agent import history, telegram

CHAT, SECRET = 111, "s3cret"


class FakeTelegram:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, chat_id, text, buttons=None):
        if self.fail:
            raise OSError("telegram down")
        self.sent.append((chat_id, text, buttons))
        return 500 + len(self.sent)


class FakeSfn:
    class exceptions:
        class TaskDoesNotExist(Exception):
            pass

        class InvalidToken(Exception):
            pass

        class TaskTimedOut(Exception):
            pass

    def __init__(self, used=False):
        self.success, self.started, self.used = [], [], used

    def send_task_success(self, taskToken, output):
        if self.used:
            raise self.exceptions.TaskDoesNotExist
        self.success.append((taskToken, json.loads(output)))

    def start_execution(self, stateMachineArn, input):
        self.started.append(json.loads(input))


@pytest.fixture
def store(tmp_path):
    return history.LocalStore(tmp_path / "h.json")


def proposal(store):
    return history.save_waiting(
        store, "proposal", {"action": "add_shard", "reasoning": "p99 1.2s"}, "TOK", "E1"
    )


def question(store):
    entry = history.save_waiting(store, "question", {"question": "Peak hour?"}, "TOK", "E1")
    telegram.notify(store, FakeTelegram(), CHAT, entry)
    return history.waiting(store.read())


def run(update, store, sfn=None, tg=None, chat=CHAT):
    sfn, tg = sfn or FakeSfn(), tg or FakeTelegram()
    update = {k: {**v, "chat": {"id": chat}} if k == "message" else v for k, v in update.items()}
    telegram.handle(update, store, tg, sfn, "ARN", lambda: "TRACE", {CHAT})
    return sfn, tg


def button(data, chat=CHAT):
    return {"callback_query": {"data": data, "message": {"chat": {"id": chat}}}}


def text(body, reply_to=None):
    msg = {"text": body}
    if reply_to:
        msg["reply_to_message"] = {"message_id": reply_to}
    return {"message": msg}


def test_notify_sends_proposal_with_buttons_that_hold_the_id_not_the_token(store):
    entry, tg = proposal(store), FakeTelegram()
    telegram.notify(store, tg, CHAT, entry)
    _, body, buttons = tg.sent[0]
    assert "add_shard" in body and "p99 1.2s" in body
    assert buttons == [("Approve", f"a:{entry['id']}"), ("Reject", f"r:{entry['id']}")]
    assert all("TOK" not in d and len(d) <= 64 for _, d in buttons)


def test_notify_failure_leaves_the_entry_waiting(store):
    entry = proposal(store)
    telegram.notify(store, FakeTelegram(fail=True), CHAT, entry)
    assert history.waiting(store.read())["task_token"] == "TOK"


def test_message_is_cut_to_the_limit():
    class Capture(telegram.Telegram):
        def __init__(self):
            pass

    sent = {}
    import urllib.request

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self, *a):
            return b'{"result": {"message_id": 1}}'

    orig = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout: (sent.update(body=json.loads(req.data)), R())[1]
    try:
        tg = Capture()
        tg.url = "https://x"
        tg.send(1, "a" * 5000)
    finally:
        urllib.request.urlopen = orig
    assert len(sent["body"]["text"]) == telegram.LIMIT


def test_approve_and_reject_return_the_token(store):
    entry = proposal(store)
    sfn, _ = run(button(f"a:{entry['id']}"), store)
    assert sfn.success == [("TOK", {"decision": "approve"})]
    sfn, _ = run(button(f"r:{entry['id']}"), store)
    assert sfn.success == [("TOK", {"decision": "reject"})]


def test_button_of_an_old_entry_does_nothing(store):
    proposal(store)
    sfn, tg = run(button("a:oldid"), store)
    assert sfn.success == [] and "not waiting" in tg.sent[0][1]


def test_button_when_nothing_waits_does_nothing(store):
    sfn, _ = run(button("a:x"), store)
    assert sfn.success == []


def test_second_press_ends_without_error(store):
    entry = proposal(store)
    sfn, _ = run(button(f"a:{entry['id']}"), store, FakeSfn(used=True))
    assert sfn.success == []


def test_reply_to_the_question_is_the_answer(store):
    q = question(store)
    sfn, _ = run(text("evening", reply_to=q["message_id"]), store)
    assert sfn.success == [("TOK", {"answer": "evening"})] and sfn.started == []


def test_text_that_is_not_a_reply_is_a_message_and_the_question_waits(store):
    question(store)
    sfn, _ = run(text("skip the maximum"), store)
    assert sfn.started == [{"message": "skip the maximum"}] and sfn.success == []
    assert history.waiting(store.read())["type"] == "question"


def test_reply_to_another_message_is_not_an_answer(store):
    question(store)
    sfn, _ = run(text("x", reply_to=1), store)
    assert sfn.success == [] and sfn.started == [{"message": "x"}]


def test_trace_command(store):
    _, tg = run(text("/trace"), store)
    assert tg.sent == [(CHAT, "TRACE", None)]


def test_other_chat_does_nothing(store):
    entry = proposal(store)
    sfn, tg = run(button(f"a:{entry['id']}", chat=999), store)
    assert sfn.success == [] and tg.sent == []
    sfn, tg = run(text("hi"), store, chat=999)
    assert sfn.started == [] and tg.sent == []


def call_webhook(store, headers, sfn):
    body = json.dumps(text("hi") | {"message": {"text": "hi", "chat": {"id": CHAT}}})
    event = {"headers": headers, "body": body}
    return telegram.webhook(event, store, FakeTelegram(), sfn, "ARN", lambda: "", {CHAT}, SECRET)


def test_webhook_checks_the_secret_header(store):
    sfn = FakeSfn()
    assert call_webhook(store, {"X-Telegram-Bot-Api-Secret-Token": "wrong"}, sfn) == {
        "statusCode": 200
    }
    assert call_webhook(store, {}, sfn)["statusCode"] == 200
    assert sfn.started == []
    call_webhook(store, {"X-Telegram-Bot-Api-Secret-Token": SECRET}, sfn)
    assert sfn.started == [{"message": "hi"}]
