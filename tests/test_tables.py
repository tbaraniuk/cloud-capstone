import pytest
from fastapi.testclient import TestClient

from capstone import coordinator

client = TestClient(coordinator.app, raise_server_exceptions=False)
USERS = {"name": "users", "partition_key": "user_id"}


@pytest.fixture(autouse=True)
def empty_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "tables.json")
    coordinator.tables.clear()


def create(body):
    return client.post("/create-table", json=body).status_code


def test_duplicate_name_keeps_the_first_definition():
    assert create(USERS) == 200
    assert create(USERS | {"partition_key": "other"}) == 409
    assert coordinator.tables["users"].partition_key == "user_id"


@pytest.mark.parametrize(
    "body",
    [
        {"name": "", "partition_key": "id"},
        {"name": "t", "partition_key": ""},
        {"name": "t", "partition_key": "id", "sort_key": "id"},
        {"name": "t"},
    ],
)
def test_invalid_definition_is_400(body):
    assert create(body) == 400
    assert coordinator.tables == {}


def test_definitions_survive_a_restart():
    orders = {"name": "orders", "partition_key": "user_id", "sort_key": "created_at"}
    assert create(USERS) == 200
    assert create(orders) == 200
    loaded = coordinator.load_tables()
    assert loaded == coordinator.tables
    assert set(loaded) == {"users", "orders"}


def test_failed_write_does_not_register(tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "TABLES_FILE", tmp_path / "missing" / "t.json")
    assert create(USERS) == 500
    assert coordinator.tables == {}


def test_list_tables_returns_the_definitions():
    assert client.post("/list-tables").json() == {"tables": []}
    create(USERS | {"sort_key": "at"})
    assert client.post("/list-tables").json() == {
        "tables": [{"name": "users", "partition_key": "user_id", "sort_key": "at"}]
    }
