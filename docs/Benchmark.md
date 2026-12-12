# Benchmark

Locust load test of the sharded store (M2). The tutor allowed Locust instead
of YCSB (Yahoo! Cloud Serving Benchmark). Code: `benchmark/load.py` (load
step) and `benchmark/locustfile.py` (workloads).

## Parameters

- Table `usertable`, partition key `id`. 10 000 records of about 1 KB
  (10 fields of 100 bytes), loaded once before the 8 runs.
- Workload A: 50% read, 50% update. Workload B: 95% read, 5% update. An
  update is `POST /create` with a full record.
- Keys are zipfian, constant 0.99.
- 1, 10, 50, and 100 users, 3 minutes per step, users start at 100 per
  second, no pause between the requests of a user, no warm-up. One run per
  step.

## Environments

Both local environments run the coordinator, 2 shards, and Locust on one
machine: Intel Core i5-12450H (12 threads), 16 GB RAM. They differ in how
the coordinator calls the shards. Run on 2026-12-09.

- `local`: a new HTTP client for every request.
- `local-pool20`: one shared HTTP client, at most 20 connections to the
  shards. A request beyond that waits for a free connection. This is the
  baseline for M3 and M5.

`local-replicated`: like `local-pool20` (one shared HTTP client, at most 20
connections), but each of the 2 shards is a replica set of 3 processes (a
leader and 2 followers, N = 3, W = 2, R = 2), so 6 shard processes. The
CSV files are in `benchmark/results/local-replicated/`. Run on 2026-12-10.

`fargate`: the stack in AWS, region eu-north-1. The coordinator and each
shard run as a separate ECS Fargate task of 0.5 vCPU and 1 GiB, and the
coordinator finds the shards by Cloud Map names. Locust runs as a one-off
Fargate task of 1 vCPU and 2 GiB in the same private subnet
(`iac/benchmark.yaml`). The image is the build of commit `2bd1ed1`, which
creates a new HTTP client for every request, like `local`. Run on
2026-12-10.

The M2 baseline is the commit `2bd1ed1`: a new HTTP client for every
request, no pool of 20 connections.

## Results: `local`

| Workload | Users | Requests | Requests/s | p50, ms | p95, ms | p99, ms | Failures |
|---|---|---|---|---|---|---|---|
| A | 1 | 13735 | 76.7 | 11 | 18 | 34 | 0 |
| A | 10 | 18750 | 104.7 | 94 | 110 | 130 | 0 |
| A | 50 | 17787 | 99.3 | 490 | 580 | 670 | 0 |
| A | 100 | 18335 | 102.4 | 950 | 1100 | 1300 | 0 |
| B | 1 | 11697 | 65.3 | 13 | 22 | 41 | 0 |
| B | 10 | 17773 | 99.2 | 99 | 120 | 130 | 0 |
| B | 50 | 18150 | 101.5 | 480 | 580 | 680 | 0 |
| B | 100 | 18229 | 101.8 | 960 | 1100 | 1200 | 0 |

## Results: `local-pool20`

| Workload | Users | Requests | Requests/s | p50, ms | p95, ms | p99, ms | Failures |
|---|---|---|---|---|---|---|---|
| A | 1 | 26583 | 148.5 | 7 | 8 | 9 | 0 |
| A | 10 | 65189 | 363.9 | 23 | 48 | 68 | 0 |
| A | 50 | 44145 | 246.4 | 150 | 510 | 800 | 0 |
| A | 100 | 25605 | 143.2 | 390 | 1900 | 2500 | 0 |
| B | 1 | 25000 | 139.9 | 7 | 8 | 9 | 0 |
| B | 10 | 43369 | 242.6 | 35 | 72 | 100 | 0 |
| B | 50 | 31630 | 176.9 | 220 | 710 | 1100 | 0 |
| B | 100 | 26709 | 149.4 | 380 | 1800 | 2400 | 0 |

## Results: `local-replicated`

| Workload | Users | Requests | Requests/s | p50, ms | p95, ms | p99, ms | Failures |
|---|---|---|---|---|---|---|---|
| A | 1 | 14401 | 80.3 | 14 | 25 | 36 | 0 |
| A | 10 | 42632 | 237.5 | 38 | 84 | 130 | 0 |
| A | 50 | 40176 | 223.9 | 210 | 280 | 510 | 0 |
| A | 100 | 30942 | 172.4 | 570 | 640 | 860 | 0 |
| B | 1 | 37858 | 211.0 | 3 | 8 | 30 | 0 |
| B | 10 | 56104 | 312.7 | 29 | 53 | 71 | 0 |
| B | 50 | 33486 | 186.6 | 260 | 320 | 340 | 0 |
| B | 100 | 24796 | 138.2 | 720 | 780 | 800 | 0 |

## Results: `fargate`

| Workload | Users | Requests | Requests/s | p50, ms | p95, ms | p99, ms | Failures |
|---|---|---|---|---|---|---|---|
| A | 1 | 11524 | 64.3 | 9 | 50 | 72 | 0 |
| A | 10 | 11805 | 65.7 | 170 | 200 | 200 | 0 |
| A | 50 | 11970 | 66.6 | 730 | 820 | 900 | 0 |
| A | 100 | 12381 | 68.9 | 1400 | 1600 | 1700 | 0 |
| B | 1 | 11534 | 64.1 | 9 | 50 | 71 | 0 |
| B | 10 | 11604 | 64.5 | 170 | 200 | 210 | 0 |
| B | 50 | 12000 | 66.7 | 730 | 830 | 890 | 0 |
| B | 100 | 12119 | 67.4 | 1500 | 1600 | 1700 | 0 |

## Results: `fargate-replicated`

Trial run in AWS, region eu-north-1, 2026-12-10 23:37-00:02 UTC. The
coordinator and 6 shard tasks of 0.5 vCPU and 1 GiB each (2 shards of 3
replicas, N = 3, W = 2, R = 2) as in `local-replicated`, with the shared HTTP client of 20 connections.
Image of commit `584e1f0`. Locust ran as a one-off Fargate task of 1 vCPU and
2 GiB, in one task right after the load step. The raw output is
`benchmark/results/fargate-replicated/locust.log`.

| Workload | Users | Requests | Requests/s | p50, ms | p95, ms | p99, ms | Failures |
|---|---|---|---|---|---|---|---|
| A | 1 | 9209 | 51.46 | 19 | 55 | 77 | 0 |
| A | 10 | 26358 | 146.60 | 60 | 160 | 200 | 0 |
| A | 50 | 22724 | 126.41 | 400 | 500 | 560 | 0 |
| A | 100 | 16748 | 93.15 | 1100 | 1200 | 1200 | 0 |
| B | 1 | 30653 | 170.52 | 4 | 28 | 36 | 0 |
| B | 10 | 29129 | 162.01 | 72 | 99 | 120 | 0 |
| B | 50 | 16893 | 93.99 | 520 | 590 | 600 | 0 |
| B | 100 | 11912 | 66.25 | 1500 | 1600 | 1600 | 0 |

## Notes

- The `fargate` steps ran one after another in one Locust task, right
  after the load step. Locust wrote no CSV files. The raw output is
  `benchmark/results/fargate/full/locust.log`, and the logs of the three app
  tasks are the `app-*.log` files next to it.
- During the run, the coordinator task was at 100% CPU (maximum per minute,
  CloudWatch `CPUUtilization`, `cpu.csv`) and each shard task at 4-7%.
  Throughput is 64-69 requests/s from 1 user on, below `local` (about 100
  requests/s from 10 users). Whether the CPU limits the throughput was not
  tested.
- On `local` without the pool, throughput stays at about 100 requests/s from 10 users
  on, and only latency grows.
- With the pool, throughput peaks at 10 users and falls at 50 and 100. At
  these steps p99 is worse than without the pool, while p50 is better. The
  cause was not measured.
- Each step ran once, so the spread between repeated runs is not known.
