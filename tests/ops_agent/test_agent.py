import json
from datetime import UTC, datetime

from test_telegram import CHAT, FakeTelegram

from capstone.ops_agent import agent

NOW = datetime(2026, 1, 1, 14, 15, tzinfo=UTC)
STATE = {
    "shards": {"shard-1": {"desired": 3, "running": 3}, "shard-2": {"desired": 3, "running": 3}},
    "last_add": "2026-01-01T13:00:00+00:00",
    "scaling_actions": [],
}


def snapshot(now):
    return agent.build_snapshot(
        now,
        lambda **a: {a["metric"]: [["T1", 1.0]]} if "shard" not in a else {f"s{a['shard']}": []},
        lambda: STATE,
        lambda: [{"name": "p99", "state": "OK", "threshold": 500.0}],
        ["1", "2"],
        2,
        3,
        300,
    )


def verdict(**changes):
    return {
        "status": "ok",
        "summary": "Fine.",
        "reasoning": "p99 140 ms.",
        "action": "none",
    } | changes


def go(model, **kwargs):
    tg = FakeTelegram()
    tg.silent = []
    send = tg.send
    tg.send = lambda chat, text, buttons=None, silent=False: (
        send(chat, text, buttons),
        tg.silent.append(silent),
    )
    result = agent.run(snapshot, model, tg, CHAT, NOW, **kwargs)
    return result, tg


def test_snapshot_has_times_alarm_thresholds_shards_and_limits():
    s = snapshot(NOW)
    assert s["time"] == NOW.isoformat() and s["metrics"]["p99"]["p99"] == [["T1", 1.0]]
    assert s["alarms"][0]["threshold"] == 500.0
    assert s["limits"] == {
        "running": 2,
        "minimum": 2,
        "maximum": 3,
        "cooldown_seconds": 300,
        "last_add": "2026-01-01T13:00:00+00:00",
    }


def test_quiet_run_is_silent():
    _, tg = go(lambda text: verdict())
    assert tg.sent[0][1].startswith("14:15 UTC · ok\nFine.") and tg.silent == [True]


def test_bad_run_has_a_notification_and_the_reasoning():
    _, tg = go(lambda text: verdict(status="critical", reasoning="p99 900 ms"))
    assert "p99 900 ms" in tg.sent[0][1] and tg.silent == [False]


def test_proposal_has_the_approve_button_with_action_and_time():
    result, tg = go(lambda text: verdict(status="warning", action="add_shard"))
    ((label, data),) = tg.sent[0][2]
    assert label == "Approve" and result["action"] == "add_shard"
    assert data == f"a:add_shard:{int(NOW.timestamp()) + agent.BUTTON_SECONDS}"
    assert "Proposal: add_shard" in tg.sent[0][1] and tg.silent == [False]


def test_action_outside_the_enum_makes_no_proposal():
    result, tg = go(lambda text: verdict(action="rebalance"))
    assert result is None and "wrong answer" in tg.sent[0][1] and tg.sent[0][2] is None


def test_model_error_gives_a_message_and_no_proposal():
    def broken(text):
        raise RuntimeError("throttled")

    result, tg = go(broken)
    assert result is None and "not available" in tg.sent[0][1] and tg.silent == [False]


def test_message_and_replied_text_are_in_the_prompt():
    seen = []
    go(lambda text: seen.append(text) or verdict(), message="why?", reply_to="14:22 UTC · warning")
    assert "Message of the user:\nwhy?" in seen[0] and "14:22 UTC · warning" in seen[0]
    json.loads(seen[0].split("Snapshot:\n")[1].split("\n\n")[0])  # the snapshot is JSON


def test_telegram_down_does_not_lose_the_run():
    class Down(FakeTelegram):
        def send(self, *args, **kwargs):
            raise OSError("down")

    assert agent.run(snapshot, lambda t: verdict(), Down(), CHAT, NOW) == verdict()


def test_long_reasoning_is_cut_and_the_action_line_stays():
    _, tg = go(lambda text: verdict(action="add_shard", reasoning="x" * 6000))
    assert len(tg.sent[0][1]) <= 4096 and tg.sent[0][1].endswith("Proposal: add_shard")


class FakeBedrock:
    """Keeps the arguments of `converse`; answers with a text block and then the tool call."""

    def converse(self, **kwargs):
        self.asked = kwargs
        content = [
            {"text": "Let me look."},
            {
                "toolUse": {
                    "toolUseId": "t1",
                    "name": "report",
                    "input": verdict(action="add_shard"),
                }
            },
        ]
        return {"output": {"message": {"role": "assistant", "content": content}}}


def test_request_to_bedrock_matches_the_converse_schema_and_forces_the_report_tool():
    from botocore.session import get_session
    from botocore.validate import validate_parameters

    client = FakeBedrock()
    assert agent.bedrock_model(client, "model-id", "system")("prompt") == verdict(
        action="add_shard"
    )
    shape = (
        get_session().get_service_model("bedrock-runtime").operation_model("Converse").input_shape
    )
    validate_parameters(client.asked, shape)  # raises ParamValidationError on a wrong field
    assert client.asked["toolConfig"]["toolChoice"] == {"tool": {"name": "report"}}
    assert client.asked["modelId"] == "model-id"


def test_remove_shard_is_a_proposal_with_the_button():
    result, tg = go(lambda text: verdict(status="warning", action="remove_shard"))
    ((_, data),) = tg.sent[0][2]
    assert result["action"] == "remove_shard" and data.startswith("a:remove_shard:")
    assert "Proposal: remove_shard" in tg.sent[0][1]


def test_the_prompt_names_the_minimum_and_the_quiet_period():
    prompt = agent.system_prompt(30, 200)
    assert "remove_shard" in prompt and "30 minutes" in prompt and "200 ms" in prompt
    assert "minimum" in prompt
