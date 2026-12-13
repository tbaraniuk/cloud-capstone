import os
import socket
import subprocess
import sys
import time

import httpx
import pytest

FAST = {
    "HOLD_SECONDS": "0.5",
    "FOLLOWER_TIMEOUT": "3",
    "WRITE_TIMEOUT": "1",
    "ENTRIES_PER_SEGMENT": "1000",
}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ShardProcesses:
    """A leader (index 0) and two followers as real processes.

    With `coordinator_url` the leader reports its shard `name` to it.
    """

    def __init__(self, start_server, tmp_path, coordinator_url=None, name="shard", **env):
        self.start_server = start_server
        self.ports = [free_port() for _ in range(3)]
        self.urls = [f"http://127.0.0.1:{port}" for port in self.ports]
        common = FAST | {"SHARD_NAME": name} | env
        leader = common | {
            "ROLE": "leader",
            "DATA_DIR": str(tmp_path / "0"),
            "SHARD_ADDRESS": self.urls[0],
        }
        if coordinator_url:
            leader |= {"COORDINATOR_URL": coordinator_url}
        self.envs = [leader]
        for i in (1, 2):
            self.envs.append(
                common
                | {
                    "ROLE": "follower",
                    "DATA_DIR": str(tmp_path / str(i)),
                    "LEADER_ADDRESS": self.urls[0],
                    "SHARD_ADDRESS": self.urls[i],
                }
            )
        self.processes = [self.start(i) for i in range(3)]

    def start(self, i):
        return self.start_server("shard", self.ports[i], self.envs[i])

    def stop(self, i):
        self.processes[i].terminate()
        self.processes[i].wait()

    def restart(self, i):
        self.stop(i)
        self.processes[i] = self.start(i)


@pytest.fixture(scope="module")
def start_server():
    """Start `capstone.<name>` as a real process, return it when it listens."""
    processes = []

    def start(name, port, env=None):
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", f"capstone.{name}:app", "--port", str(port)],
            env=os.environ | (env or {}),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(process)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                return process
            except ConnectionRefusedError:
                time.sleep(0.1)
        pytest.fail(f"{name} on port {port} did not start")

    yield start
    for process in processes:
        process.terminate()
        process.wait()


@pytest.fixture(scope="session")
def shard_client():
    with httpx.Client(trust_env=False) as client:
        yield client


def wait_for(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "condition not met"
        time.sleep(0.05)


def wait_writable(leader, seconds=10):
    """Wait until the leader has caught up and counts its followers.

    The probe is a delete of a key that does not exist: it is a log entry but
    changes no row.
    """
    key = {"table": "probe", "partition_key": "", "sort_key": ""}
    deadline = time.monotonic() + seconds
    while True:
        try:
            if (
                httpx.post(leader + "/delete", json=key, trust_env=False, timeout=5).status_code
                == 200
            ):
                return
        except httpx.HTTPError:
            pass
        assert time.monotonic() < deadline, "the leader did not become writable"
        time.sleep(0.1)


@pytest.fixture(autouse=True)
def cache_off(monkeypatch):
    """Tests read the same key again and again and expect shard calls; test_read_cache.py turns it on."""
    from capstone import coordinator

    monkeypatch.setattr(coordinator.cache, "ttl", 0)
