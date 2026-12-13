import json
from datetime import UTC, datetime, timedelta

from capstone.ops_agent import telegram

CHAT, SECRET = 111, "s3cret"
NOW = datetime(2026, 1, 1, 14, 15, tzinfo=UTC)


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def send(self, chat_id, text, buttons=None, silent=False):
        self.sent.append((chat_id, text, buttons))


VALID = f"a:add_shard:{int((NOW + timedelta(minutes=5)).timestamp())}"


def button(data=VALID, chat=CHAT):
    return {"callback_query": {"data": data, "message": {"chat": {"id": chat}}}}


def text(msg, chat=CHAT, **extra):
    return {"message": {"text": msg, "chat": {"id": chat}, **extra}}


def run(update, chat_ids=(CHAT,)):
    tg, agent, executor = FakeTelegram(), [], []
    telegram.handle(update, tg, agent.append, executor.append, set(chat_ids), now=NOW)
    return tg.sent, agent, executor


def test_approve_before_the_time_invokes_the_executor_with_the_action_and_the_chat():
    sent, _, executor = run(button())
    assert executor == [{"action": "add_shard", "chat_id": CHAT}] and sent == []


def test_approve_for_a_removal_invokes_the_executor_the_same_way():
    update = button(f"a:remove_shard:{int((NOW + timedelta(minutes=5)).timestamp())}")
    assert run(update)[2] == [{"action": "remove_shard", "chat_id": CHAT}]


def test_approve_after_the_time_does_not_invoke_the_executor():
    old = button(f"a:add_shard:{int((NOW - timedelta(seconds=1)).timestamp())}")
    sent, _, executor = run(old)
    assert executor == [] and sent == [
        (CHAT, "14:15 UTC\nThe proposal is not valid any more.", None)
    ]


def test_text_starts_a_run_with_the_text():
    sent, agent, executor = run(text("why is the p99 high?"))
    assert sent == [] and executor == []
    assert agent == [{"message": "why is the p99 high?", "reply_to": None}]


def test_reply_to_a_message_of_the_bot_carries_its_text():
    reply = {"text": "14:22 UTC · warning ...", "from": {"is_bot": True}}
    _, agent, _ = run(text("then what?", reply_to_message=reply))
    assert agent[0]["reply_to"] == "14:22 UTC · warning ..."


def test_reply_to_a_message_of_a_person_is_not_a_message_of_the_agent():
    reply = {"text": "hi", "from": {"is_bot": False}}
    _, agent, _ = run(text("then what?", reply_to_message=reply))
    assert agent[0]["reply_to"] is None


def test_other_chat_does_nothing():
    for update in (button(chat=999), text("hello", chat=999)):
        assert run(update) == ([], [], [])


def event(secret):
    update = text("hello")
    return {"headers": {"X-Telegram-Bot-Api-Secret-Token": secret}, "body": json.dumps(update)}


def test_wrong_secret_does_nothing_and_right_secret_acts_and_both_answer_200():
    agent = []
    for secret, expected in (("wrong", []), (SECRET, [{"message": "hello", "reply_to": None}])):
        agent.clear()
        reply = telegram.webhook(event(secret), FakeTelegram(), agent.append, None, {CHAT}, SECRET)
        assert reply == {"statusCode": 200} and agent == expected
