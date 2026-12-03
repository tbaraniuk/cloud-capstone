import json
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel

from capstone.ring import Ring
from capstone.rwlock import RWLock
from capstone.shard import (
    Empty,
    ExistsResponse,
    RecordResponse,
    Row,
    RowKey,
    invalid_body,
)

TABLES_FILE = Path(os.environ.get("TABLES_FILE", "tables.json"))
SHARDS_FILE = Path(os.environ.get("SHARDS_FILE", "shards.json"))


class CreateTableRequest(BaseModel):
    name: str
    partition_key: str
    sort_key: str | None = None


class CreateRequest(BaseModel):
    table: str
    record: dict[str, Any]


class KeyRequest(BaseModel):
    table: str
    key: dict[str, Any]


class RegisterShardRequest(BaseModel):
    address: str


def load_tables() -> dict[str, CreateTableRequest]:
    if not TABLES_FILE.exists():
        return {}
    saved = json.loads(TABLES_FILE.read_text())
    return {name: CreateTableRequest(**table) for name, table in saved.items()}


def load_shards() -> list[str]:
    if not SHARDS_FILE.exists():
        return []
    return json.loads(SHARDS_FILE.read_text())


def save_json(path: Path, data: Any) -> None:
    """Atomic write: a crash leaves either the old file or the new one."""
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(data))
    os.replace(tmp_path, path)


tables = load_tables()
shards = load_shards()
ring = Ring(shards)
lock = RWLock()  # record requests: shared; /register-shard: exclusive


def register_table(table: CreateTableRequest) -> None:
    """Add the table to `tables` and to TABLES_FILE.

    - HTTPException(400): empty name, empty partition key, or sort key
      equal to the partition key
    - HTTPException(409): the name is already registered
    - TABLES_FILE holds {name: table.model_dump()}; write a temporary file
      in the same directory, then rename it over TABLES_FILE
    - if the write fails, the table must not be registered
    """
    if len(table.name) == 0 or len(table.partition_key) == 0 or table.sort_key == table.partition_key:
        raise HTTPException(400)
    if table.name in tables.keys():
        raise HTTPException(409)
    

    new_tables = tables.copy()
    new_tables[table.name] = table

    data = {}
    for name, definition in new_tables.items():
        data[name] = definition.model_dump()

    save_json(TABLES_FILE, data)

    # only after the file is saved: a failed write leaves `tables` unchanged
    tables[table.name] = table


def row_key(table_name: str, attributes: dict[str, Any]) -> RowKey:
    """Take the key attributes of the table out of a record or a key."""
    table = tables.get(table_name)
    if table is None:
        raise HTTPException(404, "unknown table")

    def value(attribute: str) -> str:
        found = attributes.get(attribute)
        if not isinstance(found, str):
            raise HTTPException(400, f"key attribute {attribute!r} must be a string")
        return found

    return RowKey(
        table=table_name,
        partition_key=value(table.partition_key),
        sort_key="" if table.sort_key is None else value(table.sort_key),
    )


async def call_owner(path: str, body: RowKey) -> httpx.Response:
    """POST the body to the shard that owns its partition key."""
    # held from the lookup to the answer, so the owner cannot change in between
    async with lock.shared():
        address = ring.lookup(body.table, body.partition_key)
        if address is None:
            raise HTTPException(503, "no shard is registered")
        try:
            # ponytail: a new client per request, share one if the benchmark needs it
            async with httpx.AsyncClient(trust_env=False) as client:
                response = await client.post(address + path, json=body.model_dump())
        except httpx.TransportError:
            raise HTTPException(503, f"shard {address} is unreachable")
    if response.status_code == 404:
        raise HTTPException(404, "record not found")
    response.raise_for_status()
    return response


async def scan(client: httpx.AsyncClient, address: str):
    """All rows of a shard, read from its NDJSON stream."""
    async with client.stream("POST", f"{address}/scan") as response:
        response.raise_for_status()
        buffer = b""
        # split on "\n" only: aiter_lines() also splits on U+2028 inside a record
        async for chunk in response.aiter_bytes():
            *lines, buffer = (buffer + chunk).split(b"\n")
            for line in lines:
                yield Row.model_validate_json(line)


async def send(client: httpx.AsyncClient, address: str, path: str, row: Row) -> None:
    response = await client.post(address + path, json=row.model_dump())
    response.raise_for_status()


async def add_shard(address: str) -> None:
    """Move the rows to the new shard and add it to the ring.

    The caller holds the exclusive lock.
    """
    global shards, ring
    new_shards = shards + [address]
    new_ring = Ring(new_shards)
    moved: list[tuple[str, Row]] = []  # (old owner, row)

    async with httpx.AsyncClient(trust_env=False) as client:
        if shards:
            # 0. delete leftovers of earlier failed migrations
            for shard in new_shards:
                async for row in scan(client, shard):
                    if ring.lookup(row.table, row.partition_key) != shard:
                        await send(client, shard, "/delete", row)
            # 1. copy
            for shard in shards:
                async for row in scan(client, shard):
                    if new_ring.lookup(row.table, row.partition_key) == address:
                        await send(client, address, "/put", row)
                        moved.append((shard, row))

        # 2. switch: disk first, then memory
        save_json(SHARDS_FILE, new_shards)
        shards, ring = new_shards, new_ring

        # 3. delete the old copies
        for shard, row in moved:
            await send(client, shard, "/delete", row)


app = FastAPI()
app.add_exception_handler(RequestValidationError, invalid_body)


@app.post("/create-table")
async def create_table(request: CreateTableRequest) -> Empty:
    register_table(request)
    return Empty()


@app.post("/create")
async def create(request: CreateRequest) -> Empty:
    key = row_key(request.table, request.record)
    await call_owner("/put", Row(**key.model_dump(), record=request.record))
    return Empty()


@app.post("/read")
async def read(request: KeyRequest) -> RecordResponse:
    response = await call_owner("/get", row_key(request.table, request.key))
    return RecordResponse(**response.json())


@app.post("/exists")
async def exists(request: KeyRequest) -> ExistsResponse:
    response = await call_owner("/exists", row_key(request.table, request.key))
    return ExistsResponse(**response.json())


@app.post("/delete")
async def delete(request: KeyRequest) -> Empty:
    await call_owner("/delete", row_key(request.table, request.key))
    return Empty()


@app.post("/register-shard")
async def register_shard(request: RegisterShardRequest) -> Empty:
    if not request.address:
        raise HTTPException(400, "empty address")
    async with lock.exclusive():
        if request.address not in shards:
            try:
                await add_shard(request.address)
            except httpx.HTTPError as error:
                raise HTTPException(503, f"migration failed: {error!r}")
    return Empty()
