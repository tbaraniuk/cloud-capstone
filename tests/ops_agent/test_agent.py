import json

import pytest

from capstone.ops_agent import agent, history


def call(name, **input):
    return {
        "role": "assistant",
        "content": [{"toolUse": {"toolUseId": "u", "name": name, "input": input}}],
    }


class FakeModel:
    """Returns the scripted replies one by one and remembers what it was asked."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    def __call__(self, messages):
        self.asked.append(list(messages))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def store(tmp_path):
    return history.LocalStore(tmp_path / "history.json")


@pytest.fixture
def trace(tmp_path):
    return agent.Trace(history.LocalStore(tmp_path / "trace.json"))


TOOLS = {
    "get_metrics": lambda metric, minutes: {"p99": 0.9},
    "get_shard_state": lambda: {"shards": 2},
}


def test_finish_ends_the_run_and_saves_the_note(store, trace):
    result = agent.tick(store, trace, FakeModel(call("finish", note="all fine")), TOOLS, 5)
    assert result == {"end": "finish", "note": "all fine"}
    assert store.read()["entries"][0]["text"] == "all fine"


def test_propose_action_ends_the_run_with_the_action(store, trace):
    model = FakeModel(call("propose_action", action="add_shard", reasoning="p99 0.9"))
    result = agent.tick(store, trace, model, TOOLS, 5)
    assert result == {"end": "propose_action", "action": "add_shard", "reasoning": "p99 0.9"}
    assert store.read()["entries"] == []  # saved with the token by the next state


def test_ask_user_ends_the_run_with_the_question(store, trace):
    result = agent.tick(store, trace, FakeModel(call("ask_user", question="why?")), TOOLS, 5)
    assert result == {"end": "ask_user", "question": "why?"}


def test_cap_ends_the_run_with_no_proposal(store, trace):
    model = FakeModel(*[call("get_shard_state")] * 3)
    result = agent.tick(store, trace, model, TOOLS, 3)
    assert result == {"end": "cap"}
    assert trace.events[-1]["kind"] == "end" and trace.events[-1]["tool"] == "cap"


def test_trace_holds_both_tool_calls_with_their_results(store, trace):
    model = FakeModel(
        call("get_metrics", metric="p99", minutes=5),
        call("get_shard_state"),
        call("finish", note="ok"),
    )
    agent.tick(store, trace, model, TOOLS, 5)
    saved = json.loads(trace.store.path.read_text())
    tools = [(e["name"], e["result"]) for e in saved if e["kind"] == "tool"]
    assert tools == [("get_metrics", {"p99": 0.9}), ("get_shard_state", {"shards": 2})]
    assert [e["kind"] for e in saved].count("model") == 3
    assert saved[-1]["kind"] == "end"


def test_tool_result_goes_back_to_the_model(store, trace):
    model = FakeModel(call("get_shard_state"), call("finish", note="ok"))
    agent.tick(store, trace, model, TOOLS, 5)
    last = model.asked[1][-1]["content"][0]["toolResult"]
    assert last["content"] == [{"json": {"shards": 2}}]


@pytest.mark.parametrize("kind", ["proposal", "question"])
def test_tick_with_something_waiting_does_not_call_the_model(store, trace, kind):
    history.save_waiting(store, kind, {}, "T", "E")
    model = FakeModel()  # would fail on any call
    assert agent.tick(store, trace, model, TOOLS, 5) == {"end": "waiting"}
    assert model.asked == []


def test_message_while_something_waits_is_added_and_is_not_an_answer(store, trace):
    history.save_waiting(store, "question", {"question": "why?"}, "T", "E")
    model = FakeModel()
    agent.tick(store, trace, model, TOOLS, 5, message="skip the maximum")
    entries = store.read()["entries"]
    assert [e["type"] for e in entries] == ["question", "message"]
    assert entries[0]["status"] == "waiting" and "answer" not in entries[0]
    assert model.asked == []


def test_message_is_given_to_the_model_when_nothing_waits(store, trace):
    model = FakeModel(call("finish", note="no"))
    agent.tick(store, trace, model, TOOLS, 5, message="add a shard")
    assert model.asked[0][0]["content"] == [{"text": "add a shard"}]
    assert store.read()["entries"][0]["text"] == "add a shard"


def test_model_error_gives_no_proposal_and_an_error_in_the_trace(store, trace):
    result = agent.tick(store, trace, FakeModel(RuntimeError("not enabled")), TOOLS, 5)
    assert result == {"end": "error"}
    assert store.read()["entries"] == []
    saved = json.loads(trace.store.path.read_text())
    assert saved[-1]["kind"] == "error" and "not enabled" in saved[-1]["error"]
