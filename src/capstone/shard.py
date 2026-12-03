import asyncio
import logging
import os
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel


class RowKey(BaseModel):
    table: str
    partition_key: str
    sort_key: str  # empty if the table has no sort key


class Row(RowKey):
    """Body of /put and one line of /scan."""

    record: dict[str, Any]


class Empty(BaseModel):
    pass


class RecordResponse(BaseModel):
    record: dict[str, Any]


class ExistsResponse(BaseModel):
    exists: bool


async def register(coordinator_url: str, address: str) -> None:
    """Repeat the registration until the coordinator accepts it."""
    # no read timeout: the answer comes only after the migration
    timeout = httpx.Timeout(None, connect=5)
    async with httpx.AsyncClient(trust_env=False, timeout=timeout) as client:
        while True:
            try:
                response = await client.post(
                    f"{coordinator_url}/register-shard", json={"address": address}
                )
                response.raise_for_status()
                return
            except httpx.HTTPError as error:
                logging.getLogger("uvicorn.error").error("registration failed: %r", error)
                await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    coordinator_url = os.environ.get("COORDINATOR_URL")
    address = os.environ.get("SHARD_ADDRESS")  # as the coordinator reaches us
    task = None
    if coordinator_url and address:
        # in the background: the server accepts connections only after startup,
        # and the coordinator calls /scan on this shard during registration
        task = asyncio.create_task(register(coordinator_url, address))
    yield
    if task:
        task.cancel()


app = FastAPI(lifespan=lifespan)

# (table, partition_key, sort_key) -> record; in memory only, durability is M3
rows: dict[tuple[str, str, str], dict[str, Any]] = {}


@app.exception_handler(RequestValidationError)
async def invalid_body(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": str(error)}, status_code=400)


def row_id(key: RowKey) -> tuple[str, str, str]:
    return key.table, key.partition_key, key.sort_key


@app.post("/put")
async def put(row: Row) -> Empty:
    rows[row_id(row)] = row.record
    return Empty()


@app.post("/get")
async def get(key: RowKey) -> RecordResponse:
    record = rows.get(row_id(key))
    if record is None:
        raise HTTPException(404, "record not found")
    return RecordResponse(record=record)


@app.post("/exists")
async def exists(key: RowKey) -> ExistsResponse:
    return ExistsResponse(exists=row_id(key) in rows)


@app.post("/delete")
async def delete(key: RowKey) -> Empty:
    rows.pop(row_id(key), None)
    return Empty()


async def scan_lines():
    """All rows as NDJSON: one Row as JSON per line, each ending with "\\n".

    The coordinator reads this stream during migration. Other requests can run
    between two yields, and they can change `rows`.
    """
    for (table, partition_key, sort_key), record in list(rows.items()):
        row = Row(
            table=table, partition_key=partition_key, sort_key=sort_key, record=record
        )
        yield row.model_dump_json() + "\n"


@app.post("/scan")
async def scan() -> StreamingResponse:
    return StreamingResponse(scan_lines(), media_type="application/x-ndjson")
