# ADR-0009: Log structure and ordering

- **Milestone:** M3 — Adding durability with replication

## Glossary

- **NDJSON** (Newline-Delimited JSON): one JSON object per line.
- **CRC** (Cyclic Redundancy Check): a checksum that detects damaged data.
- **fsync**: forces the buffered data of a file to the disk.

## Context

The rows of a shard are kept in memory. Each replica needs a log to restore
them after a restart, and the leader needs it to send a follower what it
missed ([ADR-0008](0008-replica-synchronisation.md)).

## Decision

Each replica keeps one log per shard in **local files**. On Fargate this is
the ephemeral storage of the task. It is lost when the task is replaced, and
the replica then starts with an empty disk ([ADR-0008](0008-replica-synchronisation.md)).

### Entry

One line of **NDJSON**. An entry is an operation: a `put` with the whole
record, or a `delete` with the key.

```
{"offset":5,"op":"put","table":"users","partition_key":"u1","sort_key":"","record":{"name":"A"}}
{"offset":6,"op":"delete","table":"users","partition_key":"u1","sort_key":""}
```

A last line without `\n` is an unfinished write. It is cut off at start.
For now, if any other line is damaged, the replica stops with an error.

### Segments and snapshot

```
shard-1/
  snapshot.ndjson     # all rows and the offset of the snapshot (2000)
  00000001001.log     # entries 1001–2000, kept for catch-up
  00000002001.log     # active segment
```

- A segment is named by its first offset.
- When a segment is created, the directory is synced.
- A new segment starts after a configured **number of entries**. A snapshot
  is made at the same moment.
- **One previous segment** is kept.
- A snapshot is written to a temporary file, synced, renamed over the old
  one, and the directory is synced. Only then old segments are deleted.
- A restart loads the snapshot, then applies the entries after its offset.
- If the leader no longer has the entries a follower needs, it sends the
  snapshot first.

### fsync

**On every entry.** A follower does it before its next request, which
acknowledges the entry, and the leader before it sends the entry. `fsync` is called directly in the request handler.

### Ordering

- Inside a shard the order is total: offsets grow without gaps.
- A follower checks every answer: the first entry has its own offset + 1,
  and the next offsets follow without gaps. Otherwise it drops the answer
  and sends the request again.
- There is no order between shards.
- Between giving an offset, appending the entry, and applying it there is no
  `await`, so another request cannot get in between. This holds with one
  worker process.

## Considered options

### Where the log is kept

| Option | Pros | Cons |
|---|---|---|
| **Local file** | • No new service. The order and the offsets are under our control. | • We write appending, recovery, and catch-up ourselves. |
| **Kafka** | • Offsets, order in a partition, and storage are ready. | • One more cluster to run and pay for. |
| **RabbitMQ** | • Delivery is ready. | • A normal queue deletes a message after the acknowledgement. Reading again needs streams. |
| **S3** | • Very durable storage. | • Only S3 Express One Zone can append to an object. Otherwise each entry or batch is a new object. |

### Format

| Option | Pros | Cons |
|---|---|---|
| **NDJSON** | • Readable. Already used by `/scan`. The least code. | • Damage that leaves the JSON valid is not detected. |
| **NDJSON with CRC** | • Damage is detected, and the file is still readable. | • More code. |
| **Binary: length, CRC, data** | • Compact. Entries can be skipped without parsing. | • A script is needed to read the log.<br>• A damaged length field loses the borders of all later entries. |

### Keeping the log small

| Option | Pros | Cons |
|---|---|---|
| **Never truncate** | • No snapshot code. | • Disk use and restart time grow with every write. |
| **Snapshot and one log file** | • A short restart. | • A follower that is a little behind the snapshot needs the whole snapshot. |
| **Segments and snapshot** | • Old files are deleted whole, and recent entries stay for catch-up. | • The most code. |

### When a new segment starts

| Option | Pros | Cons |
|---|---|---|
| **Number of entries** | • Easy to explain and to test. | • The file size depends on the record size. |
| **File size** | • Limits the disk use directly. | • The moment of rotation is harder to predict in a test. |
| **Time** | • A predictable period. | • Limits neither the disk use nor the number of entries. |

### When to call fsync

| Option | Pros | Cons |
|---|---|---|
| **On every entry** | • The simplest. | • Every write pays for the disk. |
| **Group commit**<br>Writes that arrive during an `fsync` share the next one. | • The same durability and more writes per second under load. | • A queue, and error handling for a whole batch. |
| **Periodically** | • The fastest. | • Confirmed writes can be lost. |

## Consequences

- Damage inside a log file can go unnoticed. A CRC for each entry is to be
  added later.
- A replica with a damaged log does not start.
- While `fsync` runs, the replica serves no other request, reads included.
- The number of entries in a segment is not chosen yet.
- If `fsync` limits the throughput in the Locust benchmark results, group
  commit can replace it without a format change.
