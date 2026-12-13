import os

import pytest

from capstone.replication.journal import Journal


def put(offset, name="A"):
    return {
        "offset": offset,
        "op": "put",
        "table": "users",
        "partition_key": "u1",
        "sort_key": "",
        "record": {"name": name},
    }


def row(name):
    return {"table": "users", "partition_key": "u1", "sort_key": "", "record": {"name": name}}


def segments(path):
    return sorted(p.name for p in path.glob("*.log"))


def test_empty_directory_is_an_empty_log(tmp_path):
    assert Journal(tmp_path / "data", 100).load() == (0, [], [])


def test_restart_replays_entries(tmp_path):
    journal = Journal(tmp_path, 100)
    journal.load()
    journal.append(put(1))
    journal.append(put(2))

    journal = Journal(tmp_path, 100)  # restart
    assert journal.load() == (0, [], [put(1), put(2)])
    journal.append(put(3))
    assert Journal(tmp_path, 100).load()[2] == [put(1), put(2), put(3)]


def test_offsets_must_be_consecutive(tmp_path):
    journal = Journal(tmp_path, 100)
    journal.load()
    journal.append(put(1))
    with pytest.raises(ValueError):
        journal.append(put(3))


def test_every_append_is_fsynced(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd))
    journal = Journal(tmp_path, 100)
    journal.load()
    calls.clear()  # creating the segment also syncs its directory
    journal.append(put(1))
    journal.append(put(2))
    assert len(calls) == 2


def test_unfinished_last_line_is_cut_off(tmp_path):
    journal = Journal(tmp_path, 100)
    journal.load()
    journal.append(put(1))
    segment = tmp_path / "00000000001.log"
    segment.write_bytes(
        segment.read_bytes() + b'{"offset":2,"op":"pu'
    )  # crash in the middle of a write

    journal = Journal(tmp_path, 100)
    assert journal.load()[2] == [put(1)]
    journal.append(put(2))  # must start on a new line
    assert Journal(tmp_path, 100).load()[2] == [put(1), put(2)]


def test_damaged_line_stops_the_replica(tmp_path):
    (tmp_path / "00000000001.log").write_bytes(b'{"offset":1}\nnot json\n{"offset":3}\n')
    with pytest.raises(ValueError):
        Journal(tmp_path, 100).load()


def test_roll(tmp_path):
    journal = Journal(tmp_path, 3)
    journal.load()
    for offset in (1, 2, 3):
        journal.append(put(offset))
    assert journal.full
    journal.roll([row("C")])
    assert not journal.full
    assert segments(tmp_path) == ["00000000001.log", "00000000004.log"]

    for offset in (4, 5, 6):
        journal.append(put(offset))
    journal.roll([row("F")])
    assert segments(tmp_path) == ["00000000004.log", "00000000007.log"]  # segment 1 is deleted


def test_restart_after_roll(tmp_path):
    journal = Journal(tmp_path, 3)
    journal.load()
    for offset in (1, 2, 3):
        journal.append(put(offset))
    journal.roll([row("C")])
    journal.append(put(4))
    journal.append(put(5))

    journal = Journal(tmp_path, 3)  # segment 1 is still on the disk, but the snapshot covers it
    assert journal.load() == (3, [row("C")], [put(4), put(5)])
    assert journal.last == 5
    journal.append(put(6))
    assert journal.full


def test_crash_after_snapshot(tmp_path):
    journal = Journal(tmp_path, 3)
    journal.load()
    for offset in (1, 2, 3):
        journal.append(put(offset))
    journal.roll([row("C")])
    (tmp_path / "00000000004.log").unlink()  # the crash: the new segment was not created

    journal = Journal(tmp_path, 3)
    assert journal.load() == (3, [row("C")], [])
    assert journal.full  # the caller rolls again
    journal.roll([row("C")])
    journal.append(put(4))
    assert segments(tmp_path) == ["00000000001.log", "00000000004.log"]


def test_crash_before_snapshot(tmp_path):
    journal = Journal(tmp_path, 3)
    journal.load()
    for offset in (1, 2, 3):
        journal.append(put(offset))  # the process dies here, before roll

    journal = Journal(tmp_path, 3)
    assert journal.load() == (0, [], [put(1), put(2), put(3)])
    assert journal.full


def test_entries_after(tmp_path):
    journal = Journal(tmp_path, 3)
    journal.load()
    for offset in range(1, 7):
        journal.append(put(offset))
        if journal.full:
            journal.roll([])  # segments 4 and 7 are kept, 1 is deleted
    journal.append(put(7))

    assert journal.entries_after(7) == []
    assert journal.entries_after(5) == [put(6), put(7)]
    assert journal.entries_after(3) == [put(4), put(5), put(6), put(7)]
    assert journal.entries_after(2) is None
