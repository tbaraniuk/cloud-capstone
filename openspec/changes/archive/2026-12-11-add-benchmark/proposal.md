## Why

M2 task 7 asks to benchmark the sharded store and keep the numbers as the
baseline for M3 and M5. The assignment names YCSB (Yahoo! Cloud Serving
Benchmark); the tutor allowed Locust instead.

## What Changes

- Add a Locust benchmark: load the records, then run workloads A and B.
- Run it locally and on AWS with the same parameters.
- Keep the results in the repository.

Out of scope: CI/CD, autoscaling.

## Capabilities

### New Capabilities

- `benchmark`: what load is sent to the store and which numbers are kept.

### Modified Capabilities

None.

## Impact

- New files: the Locust script and the results.
- Changed files: `pyproject.toml`, `uv.lock`, `README.md`.
- The AWS run depends on `add-app-stack` being implemented first.
- The AWS run is billed to the author's personal AWS account.
