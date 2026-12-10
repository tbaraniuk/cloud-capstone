from typing import ClassVar

import httpx
import pytest
from mcp import Client

from capstone import mcp_server

COORDINATOR_ANSWERS = {
    "/exists": httpx.Response(200, json={"exists": True}),
    "/create": httpx.Response(200, json={}),
    "/read": httpx.Response(200, json={"record": {"id": "1", "name": "a"}}),
    "/delete": httpx.Response(200, json={}),
}


@pytest.fixture
def requests(monkeypatch):
    """Replace the coordinator by a fake that answers from a table and records the requests."""

    class Seen(list):
        answers: ClassVar = dict(COORDINATOR_ANSWERS)

    seen = Seen()
    answers = seen.answers

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.read().decode()))
        return answers[request.url.path]

    monkeypatch.setattr(
        mcp_server,
        "client",
        httpx.AsyncClient(base_url="http://coordinator", transport=httpx.MockTransport(handler)),
    )
    return seen


@pytest.mark.anyio
async def test_tool_list_has_only_the_four_tools():
    async with Client(mcp_server.mcp) as agent:
        tools = (await agent.list_tools()).tools
    assert {tool.name for tool in tools} == {"exists", "create", "read", "delete"}
    assert all(tool.description and tool.input_schema["required"] for tool in tools)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "tool, arguments, path",
    [
        ("exists", {"table": "t", "key": {"id": "1"}}, "/exists"),
        ("create", {"table": "t", "record": {"id": "1"}}, "/create"),
        ("read", {"table": "t", "key": {"id": "1"}}, "/read"),
        ("delete", {"table": "t", "key": {"id": "1"}}, "/delete"),
    ],
)
async def test_each_tool_sends_one_request_and_returns_the_answer(requests, tool, arguments, path):
    async with Client(mcp_server.mcp) as agent:
        result = await agent.call_tool(tool, arguments)
    assert not result.is_error
    assert [p for p, _ in requests] == [path]
    assert result.structured_content == requests.answers[path].json()


@pytest.mark.anyio
async def test_missing_argument_is_rejected_before_any_request(requests):
    async with Client(mcp_server.mcp) as agent:
        result = await agent.call_tool("read", {"table": "t"})
    assert result.is_error
    assert requests == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status, text", [(404, "record not found"), (404, "unknown table"), (503, "no shard")]
)
async def test_coordinator_error_reaches_the_agent(requests, status, text):
    requests.answers["/read"] = httpx.Response(status, json={"detail": text})
    async with Client(mcp_server.mcp) as agent:
        result = await agent.call_tool("read", {"table": "t", "key": {"id": "1"}})
    assert result.is_error
    assert str(status) in result.content[0].text and text in result.content[0].text


@pytest.mark.anyio
async def test_server_survives_a_coordinator_that_is_down(requests, monkeypatch):
    def down(request):
        raise httpx.ConnectError("refused")

    good = mcp_server.client
    monkeypatch.setattr(
        mcp_server,
        "client",
        httpx.AsyncClient(base_url="http://coordinator", transport=httpx.MockTransport(down)),
    )
    async with Client(mcp_server.mcp) as agent:
        failed = await agent.call_tool("exists", {"table": "t", "key": {"id": "1"}})
        monkeypatch.setattr(mcp_server, "client", good)
        served = await agent.call_tool("exists", {"table": "t", "key": {"id": "1"}})
    assert failed.is_error and "unreachable" in failed.content[0].text
    assert not served.is_error
