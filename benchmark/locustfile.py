"""Workloads A (50% read, 50% update) and B (95% read, 5% update).

    uv run locust -f benchmark/locustfile.py WorkloadA --host http://127.0.0.1:9000 \
        --headless -u 10 -r 100 -t 3m

Load the records first: benchmark/load.py. There is no wait_time, so a user
sends the next request as soon as the previous answer arrives.
"""

import itertools
import random
from typing import ClassVar

from load import RECORDS, TABLE, key, record
from locust import HttpUser

THETA = 0.99  # the YCSB default

# Key number i (counted from 0) is chosen with weight 1 / (i + 1) ** THETA.
# Cumulative weights let random.choices pick with a binary search.
CUM_WEIGHTS = list(itertools.accumulate(1 / (i + 1) ** THETA for i in range(RECORDS)))


def zipfian_index() -> int:
    return random.choices(range(RECORDS), cum_weights=CUM_WEIGHTS)[0]


class Workload(HttpUser):
    abstract = True

    def read(self):
        self.client.post("/read", json={"table": TABLE, "key": {"id": key(zipfian_index())}})

    def update(self):
        # /create overwrites, so a full record is an update
        self.client.post("/create", json={"table": TABLE, "record": record(zipfian_index())})


class WorkloadA(Workload):
    tasks: ClassVar = {Workload.read: 50, Workload.update: 50}


class WorkloadB(Workload):
    tasks: ClassVar = {Workload.read: 95, Workload.update: 5}
