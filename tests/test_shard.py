import json

import pytest
from fastapi.testclient import TestClient

from capstone.shard import app, rows

client = TestClient(app)
KEY = {"table": "users", "partition_key": "42", "sort_key": ""}


@pytest.fixture(autouse=True)
def empty_shard():
    rows.clear()


def put(key, record):
    assert client.post("/put", json=key | {"record": record}).status_code == 200


def test_put_get_exists_delete():
    assert client.post("/exists", json=KEY).json()["exists"] is False
    assert client.post("/get", json=KEY).json()["record"] is None  # 200: "not found" has an offset

    put(KEY, {"name": "Ann"})
    put(KEY, {"name": "Bob"})  # replaces
    assert client.post("/exists", json=KEY).json()["exists"] is True
    assert client.post("/get", json=KEY).json()["record"] == {"name": "Bob"}

    assert client.post("/delete", json=KEY).status_code == 200
    assert client.post("/delete", json=KEY).status_code == 200  # missing is fine
    assert client.post("/get", json=KEY).json()["record"] is None


def test_invalid_body_is_400():
    assert client.post("/get", json={"table": "users"}).status_code == 400


def test_same_key_in_two_tables_does_not_collide():
    other = KEY | {"table": "orders"}
    put(KEY, {"n": 1})
    put(other, {"n": 2})
    assert client.post("/get", json=KEY).json()["record"] == {"n": 1}
    assert client.post("/get", json=other).json()["record"] == {"n": 2}


def test_scan_returns_every_row_as_one_line():
    other = KEY | {"table": "orders"}
    put(KEY, {"n": 1})
    put(other, {"n": 2})
    response = client.post("/scan", json={})
    assert response.text.endswith("\n")
    lines = [json.loads(line) for line in response.text.splitlines()]
    assert lines == [KEY | {"record": {"n": 1}}, other | {"record": {"n": 2}}]
