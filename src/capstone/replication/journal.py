import json
import os
from pathlib import Path
from typing import BinaryIO

SNAPSHOT = "snapshot.ndjson"


def _line(item: dict) -> bytes:
    return json.dumps(item, separators=(",", ":")).encode() + b"\n"


def sync_directory(directory: Path) -> None:
    """Make the creation and the removal of files in the directory durable."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    """The journal of one replica: segments and a snapshot in one directory (ADR-0009).

        snapshot.ndjson   first line {"offset": N}, then one row per line
        00000001001.log   a segment, named by the offset of its first entry

    One writer, no locking: the shard runs with one worker process and appends
    from the request handler, with no `await` in between.

    The caller applies an entry to its rows after `append`. When `full` is true
    it calls `roll(rows)`, so the snapshot holds the state after the last entry.
    """

    def __init__(self, directory, entries_per_segment: int):
        self.dir = Path(directory)
        self.entries_per_segment = entries_per_segment
        self.first = 1  # offset of the first entry of the active segment
        self.last = 0  # offset of the last entry in the journal
        self.file: BinaryIO  # the active segment, open after `load`

    @property
    def full(self) -> bool:
        return self.last - self.first + 1 >= self.entries_per_segment

    def load(self) -> tuple[int, list[dict], list[dict]]:
        """Return (snapshot offset, snapshot rows, entries after the snapshot).

        Opens the active segment for appending. Call once at start. After a
        call, check `full`: a crash during `roll` can leave a full segment.
        """
        self.dir.mkdir(parents=True, exist_ok=True)
        offset, rows = 0, []
        if (self.dir / SNAPSHOT).exists():
            header, *rows = self._read(self.dir / SNAPSHOT, may_be_unfinished=False)
            offset = header["offset"]

        segments = sorted(self.dir.glob("*.log"))
        entries = []
        for i, path in enumerate(segments):
            # only the active (last) segment can end with an unfinished write
            read = self._read(path, may_be_unfinished=i == len(segments) - 1)
            entries += [entry for entry in read if entry["offset"] > offset]

        self.last = entries[-1]["offset"] if entries else offset
        self._open_segment(int(segments[-1].stem) if segments else offset + 1)
        return offset, rows, entries

    def append(self, entry: dict) -> None:
        """Write one entry and `fsync` it. Returns when it is on the disk."""
        if entry["offset"] != self.last + 1:
            raise ValueError(f"offset {entry['offset']} after {self.last}")
        # one write call, so a crash leaves at most one unfinished line at the end
        self.file.write(_line(entry))
        self.file.flush()
        os.fsync(self.file.fileno())
        self.last = entry["offset"]

    def entries_after(self, offset: int) -> list[dict] | None:
        """Entries with an offset greater than `offset`; None if some were deleted.

        None means the caller needs the snapshot first.
        ponytail: reads the kept segments on every call. Keep the tail in
        memory if the benchmark shows that this is slow.
        """
        segments = sorted(self.dir.glob("*.log"))
        if offset + 1 < int(segments[0].stem):
            return None
        read = (self._read(path, may_be_unfinished=False) for path in segments)
        return [entry for entries in read for entry in entries if entry["offset"] > offset]

    def roll(self, rows) -> None:
        """Snapshot the rows at the last offset, start a new segment, delete old ones.

        `rows` is an iterable of dicts, the state after the last entry.
        The order matters: the old segments are deleted only after the new
        snapshot is on the disk.
        """
        temporary = self.dir / (SNAPSHOT + ".tmp")
        with temporary.open("wb") as file:
            file.write(_line({"offset": self.last}))
            for row in rows:
                file.write(_line(row))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self.dir / SNAPSHOT)
        sync_directory(self.dir)

        self.file.close()
        self._open_segment(self.last + 1)
        for old in sorted(self.dir.glob("*.log"))[:-2]:  # keep the previous and the new
            old.unlink()

    def install(self, offset: int, rows) -> None:
        """Replace the whole journal with a snapshot received from the leader."""
        self.last = offset
        self.roll(rows)
        for old in sorted(self.dir.glob("*.log"))[:-1]:  # all but the new segment
            old.unlink()

    def _open_segment(self, first: int) -> None:
        path = self.dir / f"{first:011d}.log"
        created = not path.exists()
        self.file = path.open("ab")
        self.first = first
        if created:
            sync_directory(self.dir)  # without it the new file can vanish after a crash

    def _read(self, path: Path, may_be_unfinished: bool) -> list[dict]:
        data = path.read_bytes()
        # A last line without "\n" is a write that did not finish, so it was
        # never confirmed or sent. Cut it off.
        end = data.rfind(b"\n") + 1
        if end < len(data):
            if not may_be_unfinished:
                raise ValueError(f"{path}: unfinished line")
            with path.open("r+b") as file:
                file.truncate(end)
                os.fsync(file.fileno())
        try:
            return [json.loads(line) for line in data[:end].splitlines()]
        except ValueError as error:
            raise ValueError(f"{path}: damaged line: {error}") from error
