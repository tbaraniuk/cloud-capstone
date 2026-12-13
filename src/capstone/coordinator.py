import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel

from capstone.cache import ReadCache
from capstone.observability import metrics
from capstone.observability.health import router as health_router
from capstone.observability.jsonlog import APP_LOGGER, Event, TraceMiddleware, traced_client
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

logger = logging.getLogger(APP_LOGGER)

TABLES_FILE = Path(os.environ.get("TABLES_FILE", "tables.json"))
SHARDS_FILE = Path(os.environ.get("SHARDS_FILE", "shards.json"))


class CreateTableRequest(BaseModel):
    name: str
    partition_key: str
    sort_key: str | None = None


class TablesResponse(BaseModel):
    tables: list[CreateTableRequest]


class CreateRequest(BaseModel):
    table: str
    record: dict[str, Any]


class KeyRequest(BaseModel):
    table: str
    key: dict[str, Any]


class RegisterShardRequest(BaseModel):
    """Report of a leader: its shard name, its address, and its caught-up followers."""

    name: str
    leader: str
    followers: list[str]


class JoinShardRequest(BaseModel):
    name: str


class ShardsResponse(BaseModel):
    shards: list[str]


class JoinStatus(BaseModel):
    """State of the join of a shard: idle (no move since the coordinator started), running,
    done (the shard is in the ring) or failed (the ring did not change, `error` says why)."""

    state: Literal["idle", "running", "done", "failed"]
    error: str | None = None


class Shard(BaseModel):
    leader: str
    followers: list[str]
    joined: bool = False  # in the ring: its rows are migrated


def load_tables() -> dict[str, CreateTableRequest]:
    if not TABLES_FILE.exists():
        return {}
    saved = json.loads(TABLES_FILE.read_text())
    return {name: CreateTableRequest(**table) for name, table in saved.items()}


def load_shards() -> dict[str, Shard]:
    if not SHARDS_FILE.exists():
        return {}
    saved = json.loads(SHARDS_FILE.read_text())
    return {name: Shard(**shard) for name, shard in saved.items()}


def save_shards(saved: dict[str, Shard]) -> None:
    save_json(SHARDS_FILE, {name: shard.model_dump() for name, shard in saved.items()})


def save_json(path: Path, data: Any) -> None:
    """Atomic write: a crash leaves either the old file or the new one."""
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(data))
    os.replace(tmp_path, path)


tables = load_tables()
shards = load_shards()  # name -> replicas; the ring has the names with `joined`
ring = Ring([name for name, shard in shards.items() if shard.joined])
lock = RWLock()  # record requests: shared; /join-shard: exclusive
# /leave-shard: writes wait while the keys of the leaving shard move, reads continue
write_gate = asyncio.Event()
write_gate.set()
migration = asyncio.Lock()  # one migration at a time, a join or a leave
# /join-shard: writes wait while the keys move to the new shard, reads continue (ADR-0018)
join_states: dict[str, JoinStatus] = {}  # shard name -> the join that failed last
join_tasks: dict[str, asyncio.Task] = {}  # a reference, so a task is not collected while it runs
METRIC_DIMENSIONS = {"role": "coordinator", "shard": "-"}  # a dimension value can not be empty
cache = ReadCache(
    float(os.environ.get("CACHE_TTL_SECONDS", "10")),  # 0 turns the cache off
    int(os.environ.get("CACHE_MAX_ENTRIES", "10000")),
)
turns: dict[str, int] = {}  # shard name -> reads so far, for round-robin
shard_client: httpx.AsyncClient  # set by `lifespan`


def register_table(table: CreateTableRequest) -> None:
    """Add the table to `tables` and to TABLES_FILE.

    - HTTPException(400): empty name, empty partition key, or sort key
      equal to the partition key
    - HTTPException(409): the name is already registered
    - TABLES_FILE holds {name: table.model_dump()}; write a temporary file
      in the same directory, then rename it over TABLES_FILE
    - if the write fails, the table must not be registered
    """
    if (
        len(table.name) == 0
        or len(table.partition_key) == 0
        or table.sort_key == table.partition_key
    ):
        raise HTTPException(400)
    if table.name in tables:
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


def owner_of(body: RowKey) -> tuple[str, Shard]:
    """The owner shard. The caller holds the lock."""
    name = ring.lookup(body.table, body.partition_key)
    if name is None:
        raise HTTPException(503, "no shard is registered")
    return name, shards[name]


async def call_leader(path: str, body: RowKey) -> None:
    """POST a write to the leader of the shard that owns its partition key."""
    while True:
        await write_gate.wait()
        # held from the lookup to the answer, so the owner cannot change in between
        async with lock.shared():
            if not write_gate.is_set():
                continue  # a leave started after the wait: wait for it
            _, shard = owner_of(body)
            try:
                response = await shard_client.post(shard.leader + path, json=body.model_dump())
            except httpx.TransportError:
                raise HTTPException(503, f"leader {shard.leader} is unreachable")
            break
    if response.status_code in (409, 503, 504):  # not a leader, catching up, or not on two replicas
        raise HTTPException(503, response.text)
    response.raise_for_status()


async def ask(address: str, path: str, body: RowKey) -> dict | None:
    """One replica's answer, None if it does not answer."""
    try:
        response = await shard_client.post(address + path, json=body.model_dump())
    except httpx.TransportError:
        return None
    return response.json() if response.status_code == 200 else None


def without_offset(answer: dict) -> dict:
    return {key: value for key, value in answer.items() if key != "offset"}


def cache_key(body: RowKey) -> tuple[str, str, str]:
    return body.table, body.partition_key, body.sort_key


async def read_cached(body: RowKey) -> dict[str, Any] | None:
    """The record of the key (None if there is none), from the cache when it holds it.

    /read and /exists share one entry per key, so a miss asks the shards for /get.
    A failed read raises and is not stored.
    """
    if not cache.on:
        return (await read_owner("/get", body))["record"]
    hit, record = cache.get(cache_key(body))
    if hit:
        metrics.emit(METRIC_DIMENSIONS, {"CacheHits": (1, "Count")})
        return record
    metrics.emit(METRIC_DIMENSIONS, {"CacheMisses": (1, "Count")})
    record = (await read_owner("/get", body))["record"]
    cache.put(cache_key(body), record)
    return record


async def read_owner(path: str, body: RowKey) -> dict:
    """Read from two replicas of the owner shard (R = 2, `quorum-reads`).

    Returns the answer without the offset.
    """
    async with lock.shared():
        name, shard = owner_of(body)
        replicas = [shard.leader, *shard.followers]
        if len(replicas) < 2:
            raise HTTPException(503, "fewer than two replicas are listed")
        # round-robin: the pairs (0, 1), (1, 2), (2, 0); the last one is the spare
        first = turns.get(name, 0)
        turns[name] = first + 1
        order = [replicas[(first + i) % len(replicas)] for i in range(len(replicas))]
        asked = order[:2]
        replies = await asyncio.gather(*(ask(a, path, body) for a in asked))
        answers = [a for a in replies if a is not None]
        if len(answers) < 2 and order[2:]:
            spare = await ask(order[2], path, body)
            if spare is not None:
                answers.append(spare)
        if len(answers) < 2:
            raise HTTPException(503, "fewer than two replicas answered")

        a, b = answers
        if without_offset(a) == without_offset(b):
            return without_offset(a)
        # read repair: the newer answer is returned only when it is on two replicas
        newer = max(a, b, key=lambda answer: answer["offset"])
        try:
            response = await shard_client.post(
                shard.leader + "/commit", json={"offset": newer["offset"]}
            )
        except httpx.TransportError:
            raise HTTPException(503, f"leader {shard.leader} is unreachable")
        if response.status_code != 200:
            raise HTTPException(503, "the leader did not confirm the newer record")
        metrics.emit(METRIC_DIMENSIONS, {"ReadRepairs": (1, "Count")})
        return without_offset(newer)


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


async def add_shard(name: str) -> None:
    """Move the rows to the new shard and add it to the ring (ADR-0018).

    Writes wait at `write_gate` while the rows are copied, reads continue from the old ring:
    the new shard is not in it, and the old shards keep all their rows until the switch. The ring
    is switched under the exclusive lock (disk first, then memory). The old copies are deleted
    after the gate is open: nothing points to them, and a failed delete is cleaned by
    the next join. The caller holds `migration`. Rows are read from and written to leaders only.
    """
    global ring
    joined = [n for n, shard in shards.items() if shard.joined]
    new_ring = Ring(joined + [name])
    moved: list[tuple[str, Row]] = []  # (old owner, row)

    async with traced_client(timeout=shard_client.timeout) as client:
        write_gate.clear()
        try:
            async with lock.exclusive():
                pass  # the writes that were in flight are done
            if joined:
                # 0. the new shard: delete leftovers of earlier failed migrations. Before the
                # copy, or a copied row would look like a leftover (the shard is not in the ring).
                async for row in scan(client, shards[name].leader):
                    await send(client, shards[name].leader, "/delete", row)
                # 1. one pass over each old shard: delete a leftover (the ring gives the row to
                # another shard), else copy the row if the new ring gives it to the new shard
                for shard in joined:
                    async for row in scan(client, shards[shard].leader):
                        if ring.lookup(row.table, row.partition_key) != shard:
                            await send(client, shards[shard].leader, "/delete", row)
                        elif new_ring.lookup(row.table, row.partition_key) == name:
                            await send(client, shards[name].leader, "/put", row)
                            moved.append((shard, row))

            # 2. switch: disk first, then memory
            async with lock.exclusive():
                save_shards(shards | {name: shards[name].model_copy(update={"joined": True})})
                shards[name].joined = True
                ring = new_ring
        finally:
            write_gate.set()

        # 3. delete the old copies
        for shard, row in moved:
            await send(client, shards[shard].leader, "/delete", row)


async def remove_shard(name: str) -> None:
    """Move the rows of the shard to the other shards and take it out of the ring.

    Reads continue during the copy, from the old ring. Writes wait at `write_gate`, so no row
    changes while it is copied. The ring is switched under the exclusive lock (disk first, then
    memory). The old rows stay: the shard stops, and the next join deletes leftovers.
    The caller holds `migration`.
    """
    global ring
    new_ring = Ring([n for n, shard in shards.items() if shard.joined and n != name])
    write_gate.clear()
    try:
        async with lock.exclusive():
            pass  # the writes that were in flight are done
        async with traced_client(timeout=shard_client.timeout) as client:
            async for row in scan(client, shards[name].leader):
                owner = new_ring.lookup(row.table, row.partition_key)
                assert owner is not None  # the last shard can not leave, so the ring is not empty
                await send(client, shards[owner].leader, "/put", row)
        async with lock.exclusive():
            save_shards(shards | {name: shards[name].model_copy(update={"joined": False})})
            shards[name].joined = False
            ring = new_ring
    finally:
        write_gate.set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global shard_client
    # one client for all record requests; extra requests wait for a connection
    limits = httpx.Limits(max_connections=20, max_keepalive_connections=20)
    # ponytail: provisional, an open question of add-replication; longer than WRITE_TIMEOUT of the shard
    timeout = httpx.Timeout(10, connect=2)
    beat = asyncio.create_task(metrics.periodic(METRIC_DIMENSIONS))
    async with traced_client(limits=limits, timeout=timeout) as shard_client:
        yield
    beat.cancel()


app = FastAPI(lifespan=lifespan)
# Starlette types a handler as taking `Exception`; this one takes the subclass it is registered for
app.add_exception_handler(RequestValidationError, invalid_body)  # type: ignore[arg-type]
app.add_middleware(TraceMiddleware)
app.add_middleware(
    metrics.RequestMetrics,
    operations={"create", "read", "exists", "delete"},
    dimensions=METRIC_DIMENSIONS,
)
app.include_router(health_router)


@app.get("/ready")
async def ready() -> dict[str, bool]:
    if not any(shard.joined for shard in shards.values()):
        raise HTTPException(503, "no shard in the ring")
    return {"ready": True}


@app.post("/create-table")
async def create_table(request: CreateTableRequest) -> Empty:
    register_table(request)
    logger.info(Event.TABLE_CREATED, extra={"details": {"table": request.name}})
    return Empty()


@app.post("/list-tables")
async def list_tables() -> TablesResponse:
    return TablesResponse(tables=list(tables.values()))


@app.post("/create")
async def create(request: CreateRequest) -> Empty:
    key = row_key(request.table, request.record)
    await call_leader("/put", Row(**key.model_dump(), record=request.record))
    cache.drop(cache_key(key))  # after the write: a drop before it could be undone by a read
    return Empty()


@app.post("/read")
async def read(request: KeyRequest) -> RecordResponse:
    record = await read_cached(row_key(request.table, request.key))
    if record is None:
        raise HTTPException(404, "record not found")
    return RecordResponse(record=record)


@app.post("/exists")
async def exists(request: KeyRequest) -> ExistsResponse:
    record = await read_cached(row_key(request.table, request.key))
    return ExistsResponse(exists=record is not None)


@app.post("/delete")
async def delete(request: KeyRequest) -> Empty:
    key = row_key(request.table, request.key)
    await call_leader("/delete", key)
    cache.drop(cache_key(key))
    return Empty()


@app.post("/register-shard")
async def register_shard(request: RegisterShardRequest) -> Empty:
    """Store the report of a leader. It answers at once and does not migrate (see /join-shard)."""
    if not request.name or not request.leader:
        raise HTTPException(400, "empty shard name or leader address")
    known = shards.get(request.name)
    shard = Shard(
        leader=request.leader,
        followers=request.followers,
        joined=known is not None and known.joined,
    )
    save_shards(shards | {request.name: shard})
    shards[request.name] = shard
    logger.info(
        Event.SHARD_REGISTERED,
        extra={
            "details": {
                "shard": request.name,
                "leader": request.leader,
                "followers": request.followers,
            }
        },
    )
    return Empty()


@app.get("/get-shards")
async def get_shards() -> ShardsResponse:
    """The names of the shards in the ring (a reported shard is not listed until it joins)."""
    return ShardsResponse(shards=sorted(name for name, shard in shards.items() if shard.joined))


def join_status(name: str) -> JoinStatus:
    """Done when the shard is in the ring and the task has ended, with the old copies deleted."""
    if name in join_tasks:
        return JoinStatus(state="running")
    if shards[name].joined:
        return JoinStatus(state="done")
    return join_states.get(name, JoinStatus(state="idle"))


async def run_join(name: str) -> None:
    """The background task of a join. Its state is in `join_states`."""
    try:
        async with migration:
            if not shards[name].joined:
                await add_shard(name)
                logger.info(Event.SHARD_JOINED, extra={"details": {"shard": name}})
    except Exception as error:  # noqa: BLE001 - a background task must record any failure
        # after the switch the status is "done" anyway: only old copies stay
        join_states[name] = JoinStatus(state="failed", error=repr(error))
        logger.error(Event.JOIN_FAILED, extra={"details": {"shard": name, "error": repr(error)}})
    else:
        join_states.pop(name, None)
    finally:
        join_tasks.pop(name, None)


@app.post("/join-shard")
async def join_shard(request: JoinShardRequest) -> JoinStatus:
    """Start the move of the rows to a reported shard. It answers at once: see `/join-status`."""
    if request.name not in shards:
        raise HTTPException(404, "the shard has not reported yet")
    if not shards[request.name].joined and request.name not in join_tasks:
        join_states.pop(request.name, None)
        join_tasks[request.name] = asyncio.create_task(run_join(request.name))
    return join_status(request.name)


@app.get("/join-status/{name}")
async def get_join_status(name: str) -> JoinStatus:
    if name not in shards:
        raise HTTPException(404, "the shard has not reported yet")
    return join_status(name)


@app.post("/leave-shard")
async def leave_shard(request: JoinShardRequest) -> Empty:
    """Move the rows of a shard to the others and take it out of the ring. The caller then stops it."""
    if request.name not in shards:
        raise HTTPException(404, "unknown shard")
    async with migration:
        if shards[request.name].joined:
            if sum(shard.joined for shard in shards.values()) < 2:
                raise HTTPException(409, "the last shard can not leave")
            try:
                await remove_shard(request.name)
            except httpx.HTTPError as error:
                raise HTTPException(503, f"migration failed: {error!r}")
            logger.info(Event.SHARD_LEFT, extra={"details": {"shard": request.name}})
    return Empty()
