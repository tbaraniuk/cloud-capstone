from test_telegram import CHAT, FakeTelegram

from capstone.ops_agent import menu, telegram

STATE = {
    "shards": {"shard-1": {"desired": 3, "running": 3}},
    "last_add": "T",
    "scaling_actions": [{"description": "Setting desired to 2"}],
}


def press(kind, chat=CHAT):
    tg = FakeTelegram()
    text = lambda k: menu.text(
        k, lambda: STATE, lambda **a: {a["metric"]: [["2026-01-01T14:01:00+00:00", 1.0]]}
    )
    update = {"callback_query": {"data": f"m:{kind}", "message": {"chat": {"id": chat}}}}
    telegram.handle(update, tg, lambda p: None, lambda p: None, {CHAT}, text)
    return tg.sent


def test_menu_command_sends_the_three_buttons():
    tg = FakeTelegram()
    update = {"message": {"text": "/menu", "chat": {"id": CHAT}}}
    telegram.handle(update, tg, None, None, {CHAT}, None)
    assert [t for t, _ in tg.sent[0][2]] == ["Shards", "Metrics", "Scaling actions"]


def test_each_button_gives_its_text():
    assert "shard-1" in press("shards")[0][1] and "last_add" in press("shards")[0][1]
    assert press("metrics")[0][1] == "p99 p99: 14:01=1\ncpu cpu: 14:01=1"
    assert "Setting desired" in press("actions")[0][1]


def test_button_from_other_chat_does_nothing():
    assert press("shards", chat=999) == []
