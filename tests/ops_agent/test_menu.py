import json

from test_telegram import CHAT, FakeSfn, FakeTelegram

from capstone.ops_agent import menu, telegram

STATE = {
    "shards": {"shard-1": {"desired": 3, "running": 3}},
    "last_add": "T",
    "scaling_actions": [{"description": "Setting desired to 2"}],
}


class FakeHttp:
    def __init__(self, token_status=200, api_status=200, down=False):
        self.calls, self.token_status, self.api_status, self.down = (
            [],
            token_status,
            api_status,
            down,
        )

    def __call__(self, url, body, headers):
        if self.down:
            raise OSError("unreachable")
        self.calls.append((url, headers))
        if url.endswith("/token"):
            return self.token_status, {"access_token": f"jwt{len(self.calls)}", "expires_in": 3600}
        return self.api_status, {"tables": [{"name": "t"}]}


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def gateway(http, clock=None):
    return menu.Gateway(
        "https://c/token", "id", "sec", "bot/read", "https://gw", http, clock or Clock()
    )


def press(kind, http=None, chat=CHAT):
    tg = FakeTelegram()
    gw = gateway(http or FakeHttp())
    text = lambda k: menu.text(k, lambda: STATE, lambda **a: {a["metric"]: [1.0]}, lambda: gw)
    update = {"callback_query": {"data": f"m:{kind}", "message": {"chat": {"id": chat}}}}
    telegram.handle(update, None, tg, FakeSfn(), "ARN", lambda: "", {CHAT}, text)
    return tg.sent


def test_menu_command_sends_the_four_buttons():
    tg = FakeTelegram()
    update = {"message": {"text": "/menu", "chat": {"id": CHAT}}}
    telegram.handle(update, None, tg, FakeSfn(), "ARN", lambda: "", {CHAT}, None)
    assert [t for t, _ in tg.sent[0][2]] == ["Shards", "Metrics", "Scaling actions", "Tables"]


def test_each_button_gives_its_text():
    assert "shard-1" in press("shards")[0][1] and "last_add" in press("shards")[0][1]
    assert "p99" in press("metrics")[0][1] and "cpu" in press("metrics")[0][1]
    assert "Setting desired" in press("actions")[0][1]
    assert '"name": "t"' in press("tables")[0][1]


def test_button_from_other_chat_does_nothing():
    assert press("shards", chat=999) == []


def test_token_is_reused_then_renewed_after_it_expires():
    http, clock = FakeHttp(), Clock()
    gw = gateway(http, clock)
    gw.list_tables()
    gw.list_tables()
    assert sum(u.endswith("/token") for u, _ in http.calls) == 1
    assert http.calls[-1][1]["Authorization"] == "Bearer jwt1"
    clock.t += 3600
    gw.list_tables()
    assert http.calls[-1][1]["Authorization"] == "Bearer jwt4"


def test_401_or_unreachable_gives_short_message():
    for http in (FakeHttp(api_status=401), FakeHttp(token_status=400), FakeHttp(down=True)):
        assert press("tables", http)[0][1] == "The tables are not available."


def test_token_request_is_client_credentials_with_basic_auth():
    http = FakeHttp()
    seen = {}
    gw = gateway(
        lambda u, b, h: (
            seen.setdefault("body", b.decode()),
            seen.setdefault("h", h),
            http(u, b, h),
        )[2]
    )
    gw.list_tables()
    assert "grant_type=client_credentials" in seen["body"] and "scope=bot%2Fread" in seen["body"]
    assert json.dumps(seen["h"]).count("Basic") == 1
