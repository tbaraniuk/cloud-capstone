"""Load step: create `usertable` and fill it with 10 000 records.

    uv run python benchmark/load.py http://127.0.0.1:9000

Run it again after a shard restarts: shards keep records in memory only.
"""

import sys

import httpx

TABLE = "usertable"
RECORDS = 10_000


def key(i: int) -> str:
    return f"user{i}"


def record(i: int) -> dict[str, str]:
    """The key plus 10 fields of 100 bytes, about 1 KB."""
    return {"id": key(i)} | {f"field{n}": "x" * 100 for n in range(10)}


def main(host: str) -> None:
    with httpx.Client(base_url=host, trust_env=False, timeout=10) as client:
        created = client.post("/create-table", json={"name": TABLE, "partition_key": "id"})
        if created.status_code != 409:  # 409: the table is registered already
            created.raise_for_status()
        for i in range(RECORDS):
            client.post("/create", json={"table": TABLE, "record": record(i)}).raise_for_status()
        for i in (0, RECORDS - 1):
            client.post("/read", json={"table": TABLE, "key": {"id": key(i)}}).raise_for_status()
    print(f"loaded {RECORDS} records into {TABLE}")


if __name__ == "__main__":
    main(sys.argv[1])
