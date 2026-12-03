import os
import socket
import subprocess
import sys
import time

import httpx
import pytest


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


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
