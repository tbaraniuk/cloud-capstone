import asyncio
import contextvars
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from capstone.observability import metrics
from capstone.observability.health import router as health_router
from capstone.observability.jsonlog import APP_LOGGER, Event, TraceMiddleware, traced_client
from capstone.replication.followers import MAX_FOLLOWERS, Followers
from capstone.replication.journal import Journal, sync_directory

logger = logging.getLogger(APP_LOGGER)

# "leader" or "follower" (ADR-0008). Unset: the shard of M2, in memory, no replicas.
ROLE = os.environ.get("ROLE")
W = 2  # replicas, the leader included, that must have a write before it succeeds
# ponytail: provisional values, the timeouts are an open question of add-replication
HOLD_SECONDS = float(os.environ.get("HOLD_SECONDS", "5"))  # how long /fetch waits for news
FOLLOWER_TIMEOUT = float(os.environ.get("FOLLOWER_TIMEOUT", "15"))  # longer than HOLD_SECONDS
WRITE_TIMEOUT = float(os.environ.get("WRITE_TIMEOUT", "5"))
# dimensions of the metrics of this node (ADR-0012); a shard without a role is the M2 shard
METRIC_DIMENSIONS = {"role": ROLE or "standalone", "shard": os.environ.get("SHARD_NAME", "-")}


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


class GetResponse(BaseModel):
    """Answer of a replica: a missing record is `None`, and the offset says how fresh the answer is."""

    record: dict[str, Any] | None
    offset: int


class ReplicaExistsResponse(BaseModel):
    exists: bool
    offset: int


class FetchRequest(BaseModel):
    address: str  # of the follower
    offset: int  # its last offset; it also acknowledges the entries up to it


class FetchResponse(BaseModel):
    last: int  # the last offset of the leader
    entries: list[dict[str, Any]]
    snapshot: bool = False  # the entries after the offset are deleted


class CommitRequest(BaseModel):
    offset: int


class SnapshotResponse(BaseModel):
    offset: int
    rows: list[dict[str, Any]]


async def report(coordinator_url: str, name: str, address: str) -> None:
    """Report the follower list to the coordinator whenever it changes.

    The leader counts a follower for a write only after the coordinator has
    accepted the list that has it.
    """
    global accepted
    async with traced_client(timeout=httpx.Timeout(5)) as client:
        first = True
        while True:
            wanted = listed_followers()
            if first or wanted != accepted:
                try:
                    response = await client.post(
                        f"{coordinator_url}/register-shard",
                        json={"name": name, "leader": address, "followers": wanted},
                    )
                    response.raise_for_status()
                    accepted, first = wanted, False
                except httpx.HTTPError as error:
                    logger.error(Event.REPORT_FAILED, extra={"details": {"error": repr(error)}})
            await asyncio.sleep(1)


async def join(coordinator_url: str, name: str) -> None:
    """Ask the coordinator to add the shard to the ring, until it succeeds (ADR-0018).

    The coordinator moves the rows in a background task, and the migration writes to this
    leader, so the follower list must be accepted before (see `report`). While the task runs,
    the shard asks for its state. After "failed", or "idle" (the coordinator restarted and lost
    the task), it asks to join again.
    """
    global joined
    async with traced_client(timeout=httpx.Timeout(5)) as client:
        while True:
            try:
                response = await client.post(f"{coordinator_url}/join-shard", json={"name": name})
                response.raise_for_status()
                while (state := response.json())["state"] == "running":
                    await asyncio.sleep(1)
                    response = await client.get(f"{coordinator_url}/join-status/{name}")
                    response.raise_for_status()
                if state["state"] == "done":
                    joined = True
                    return
                if state["state"] == "failed":
                    logger.error(Event.JOIN_FAILED, extra={"details": {"error": state["error"]}})
            except httpx.HTTPError as error:
                logger.error(Event.JOIN_FAILED, extra={"details": {"error": repr(error)}})
            await asyncio.sleep(2)


def listed_followers() -> list[str]:
    """Followers that the coordinator may read from: the caught-up ones.

    A follower stays listed until it stops sending requests.
    """
    listed = accepted or []  # reports run only with a coordinator, where it is a list
    if catching_up:
        return listed
    offsets = followers.offsets()
    return sorted(a for a, o in offsets.items() if a in listed or o >= journal.last)


async def pull(client: httpx.AsyncClient, source: str, address: str) -> None:
    """One /fetch to `source`, then store its entries or install its snapshot."""
    response = await client.post(
        f"{source}/fetch", json={"address": address, "offset": journal.last}
    )
    response.raise_for_status()
    answer = FetchResponse(**response.json())
    if answer.snapshot:
        await install_snapshot(client, source)
    else:
        store(answer)


async def follow(leader: str, address: str) -> None:
    """Fetch entries from the leader. The next request acknowledges the previous ones."""
    timeout = httpx.Timeout(HOLD_SECONDS + 5, connect=5)
    async with traced_client(timeout=timeout) as client:
        while True:
            try:
                await pull(client, leader, address)
            except (httpx.HTTPError, ValueError) as error:
                logger.error(Event.FETCH_FAILED, extra={"details": {"error": repr(error)}})
                await asyncio.sleep(1)


async def install_snapshot(client: httpx.AsyncClient, leader: str) -> None:
    response = await client.post(f"{leader}/snapshot")
    response.raise_for_status()
    answer = response.json()
    # no `await` from here: no request sees a half-replaced state
    rows.clear()
    for row in answer["rows"]:
        apply(row | {"op": "put"})
    journal.install(answer["offset"], answer["rows"])
    caught_up(answer["offset"])
    notify()
    logger.info(Event.SNAPSHOT_INSTALLED, extra={"details": {"offset": answer["offset"]}})


def caught_up(leader_last: int) -> None:
    if marker and journal.last == leader_last:
        marker.unlink(missing_ok=True)


def store(answer: FetchResponse) -> None:
    if [e["offset"] for e in answer.entries] != list(
        range(journal.last + 1, journal.last + 1 + len(answer.entries))
    ):
        raise ValueError("answer with a gap")  # stores nothing
    for entry in answer.entries:
        commit_locally(entry)
    caught_up(answer.last)


async def catch_up() -> None:
    """A leader that lost its disk takes what it lacks from a follower (ADR-0008).

    It waits for requests from both followers, because the follower with the
    greater offset has every confirmed write. Writes are rejected until then.
    """
    global catching_up
    logger.info(Event.CATCH_UP_STARTED)
    timeout = httpx.Timeout(HOLD_SECONDS + 5, connect=5)
    async with traced_client(timeout=timeout) as client:
        while catching_up:
            known = followers.offsets()
            if len(known) == MAX_FOLLOWERS:
                try:
                    await pull(client, max(known, key=lambda a: known[a]), "")
                    catching_up = False
                except (httpx.HTTPError, ValueError) as error:
                    logger.error(Event.CATCH_UP_FAILED, extra={"details": {"error": repr(error)}})
            await asyncio.sleep(0.5)
    notify()
    logger.info(Event.CATCH_UP_FINISHED, extra={"details": {"offset": journal.last}})


def begin_catching_up() -> None:
    global catching_up, catch_up_task
    if not catching_up:
        catching_up = True
        # an empty context: the task must not keep the trace id of the request that started it
        catch_up_task = asyncio.create_task(catch_up(), context=contextvars.Context())


async def expire_followers() -> None:
    while True:
        await asyncio.sleep(1)
        for address in followers.expire():
            logger.warning(Event.FOLLOWER_EXPIRED, extra={"details": {"follower": address}})


@asynccontextmanager
async def lifespan(app: FastAPI):
    global journal, marker, accepted, joined
    coordinator_url = os.environ.get("COORDINATOR_URL")
    address = os.environ.get("SHARD_ADDRESS")  # as the coordinator reaches us
    if ROLE and not os.environ.get("SHARD_NAME"):
        raise RuntimeError("SHARD_NAME is required for a replica")
    tasks = [asyncio.create_task(metrics.periodic(METRIC_DIMENSIONS, metric_values))]
    if ROLE:
        journal = Journal(
            os.environ["DATA_DIR"], int(os.environ.get("ENTRIES_PER_SEGMENT", "1000"))
        )
        restore()
        if ROLE == "leader":
            tasks.append(asyncio.create_task(expire_followers()))
            if journal.last == 0:  # no snapshot and no entries
                begin_catching_up()
                tasks.append(catch_up_task)
        else:
            # Created before the first answer and removed only when the follower
            # has everything, so also a restart before that keeps it.
            marker = Path(os.environ["DATA_DIR"]) / "catching-up"
            if journal.last == 0 and not marker.exists():  # no snapshot and no entries
                marker.touch()
                sync_directory(marker.parent)
            tasks.append(
                asyncio.create_task(
                    follow(os.environ["LEADER_ADDRESS"], os.environ["SHARD_ADDRESS"])
                )
            )
    name = os.environ.get("SHARD_NAME")
    if ROLE == "leader" and coordinator_url and address and name:
        joined = False
        accepted = []  # count no follower until the coordinator has accepted the list
        # in the background: the coordinator writes to us during the migration
        tasks.append(asyncio.create_task(report(coordinator_url, name, address)))
        tasks.append(asyncio.create_task(join(coordinator_url, name)))
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(lifespan=lifespan)
app.add_middleware(TraceMiddleware)
app.add_middleware(
    metrics.RequestMetrics,
    operations={"put", "get", "exists", "delete"},
    dimensions=METRIC_DIMENSIONS,
)
app.include_router(health_router)

# (table, partition_key, sort_key) -> record; rebuilt from the journal at start
rows: dict[tuple[str, str, str], dict[str, Any]] = {}
# None until `lifespan` makes it, and always None when ROLE is not set. Typed as a Journal:
# every use is on a replica path, where it exists.
journal: Journal = None  # type: ignore[assignment]
followers = Followers(FOLLOWER_TIMEOUT)
marker: Path | None = None  # a follower that has not caught up answers no reads
joined = True  # False for a leader from its start until /join-shard succeeds
catching_up = False  # a leader without all the confirmed writes rejects writes
catch_up_task = None
# The follower list that the coordinator has accepted. None: no coordinator, every follower counts.
accepted: list[str] | None = None

# Replaced on every change that a waiting request cares about: a new entry, or a
# follower that reports a higher offset.
changed = asyncio.Event()


def notify() -> None:
    global changed
    changed.set()
    changed = asyncio.Event()


async def wait_until(condition, timeout: float) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        try:
            await asyncio.wait_for(changed.wait(), deadline - loop.time())
        except TimeoutError:
            return condition()
    return True


@app.exception_handler(RequestValidationError)
async def invalid_body(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": str(error)}, status_code=400)


def row_id(key: RowKey) -> tuple[str, str, str]:
    return key.table, key.partition_key, key.sort_key


def apply(entry: dict) -> None:
    key = entry["table"], entry["partition_key"], entry["sort_key"]
    if entry["op"] == "put":
        rows[key] = entry["record"]
    else:
        rows.pop(key, None)


def snapshot_rows() -> list[dict]:
    return [
        {"table": t, "partition_key": p, "sort_key": s, "record": record}
        for (t, p, s), record in rows.items()
    ]


def restore() -> None:
    _, snapshot, entries = journal.load()
    for row in snapshot:
        apply(row | {"op": "put"})
    for entry in entries:
        apply(entry)
    if journal.full:  # a crash during roll
        journal.roll(snapshot_rows())


def commit_locally(entry: dict) -> None:
    """Append, apply, and roll if the segment is full. No `await` in between."""
    journal.append(entry)
    apply(entry)
    if journal.full:
        journal.roll(snapshot_rows())
    notify()


def metric_values() -> dict[str, tuple[float, str]]:
    """What the periodic line of this shard adds to the heartbeat."""
    values: dict[str, tuple[float, str]] = {"Rows": (len(rows), "Count")}
    if ROLE == "leader" and journal and (offsets := followers.offsets()):
        # the greater lag of the followers it knows, in log entries
        values["ReplicationLag"] = (journal.last - min(offsets.values()), "Count")
    return values


def quorum_failed(offset: int) -> None:
    logger.error(Event.QUORUM_FAILED, extra={"details": {"offset": offset}})
    metrics.emit(METRIC_DIMENSIONS, {"QuorumFailures": (1, "Count")})


def replicated(offset: int) -> bool:
    """Is the entry on W replicas? The leader counts only if it has the entry."""
    acked = sum(
        o >= offset for a, o in followers.offsets().items() if accepted is None or a in accepted
    )
    return (journal.last >= offset) + acked >= W


async def write(entry: dict) -> None:
    if ROLE is None:
        apply(entry)
        return
    if ROLE != "leader":
        raise HTTPException(409, "not the leader")
    if catching_up:
        raise HTTPException(503, "the leader is catching up")
    entry = {"offset": journal.last + 1} | entry
    commit_locally(entry)
    # on a timeout the entry stays in the journal, and the followers get it later
    if not await wait_until(lambda: replicated(entry["offset"]), WRITE_TIMEOUT):
        quorum_failed(entry["offset"])
        raise HTTPException(504, "the write is not on two replicas")


@app.post("/put")
async def put(row: Row) -> Empty:
    await write({"op": "put"} | row.model_dump())
    return Empty()


def check_readable() -> None:
    if marker and marker.exists():
        raise HTTPException(503, "the replica has not caught up")


@app.get("/ready")
async def ready() -> dict[str, bool]:
    check_readable()  # a follower that has not caught up
    if catching_up or not joined:
        raise HTTPException(503, "the leader is not ready")
    return {"ready": True}


def last_offset() -> int:
    return journal.last if journal else 0


@app.post("/get")
async def get(key: RowKey) -> GetResponse:
    check_readable()
    return GetResponse(record=rows.get(row_id(key)), offset=last_offset())


@app.post("/exists")
async def exists(key: RowKey) -> ReplicaExistsResponse:
    check_readable()
    return ReplicaExistsResponse(exists=row_id(key) in rows, offset=last_offset())


@app.post("/delete")
async def delete(key: RowKey) -> Empty:
    await write({"op": "delete"} | key.model_dump())
    return Empty()


def answer_after(offset: int) -> FetchResponse:
    entries = journal.entries_after(offset)
    if entries is None:
        return FetchResponse(last=journal.last, entries=[], snapshot=True)
    return FetchResponse(last=journal.last, entries=entries)


@app.post("/fetch")
async def fetch(request: FetchRequest) -> FetchResponse:
    if ROLE is None:
        raise HTTPException(409, "not a replica")
    if ROLE == "follower":  # a leader that lost its disk asks us: answer at once
        return answer_after(request.offset)
    if not followers.request(request.address, request.offset):
        raise HTTPException(409, "the shard has two followers")
    if request.offset > journal.last:  # the leader lost entries that a follower has
        begin_catching_up()
    notify()  # a writer may wait for this offset
    await wait_until(lambda: journal.last > request.offset, HOLD_SECONDS)
    return answer_after(request.offset)


@app.post("/commit")
async def commit(request: CommitRequest) -> Empty:
    """Answer when the offset is on two replicas. The coordinator uses it in read repair."""
    if ROLE != "leader":
        raise HTTPException(409, "not the leader")
    # ponytail: the same timeout as a write, the timeouts are an open question
    if not await wait_until(lambda: replicated(request.offset), WRITE_TIMEOUT):
        quorum_failed(request.offset)
        raise HTTPException(504, "the offset is not on two replicas")
    return Empty()


@app.post("/snapshot")
async def snapshot() -> SnapshotResponse:
    """All rows and the offset they are at. For a follower that is too far behind."""
    if ROLE is None:
        raise HTTPException(409, "not a replica")
    return SnapshotResponse(offset=journal.last, rows=snapshot_rows())


async def scan_lines():
    """All rows as NDJSON: one Row as JSON per line, each ending with "\\n".

    The coordinator reads this stream during migration. Other requests can run
    between two yields, and they can change `rows`.
    """
    for (table, partition_key, sort_key), record in list(rows.items()):
        row = Row(table=table, partition_key=partition_key, sort_key=sort_key, record=record)
        yield row.model_dump_json() + "\n"


@app.post("/scan")
async def scan() -> StreamingResponse:
    return StreamingResponse(scan_lines(), media_type="application/x-ndjson")
