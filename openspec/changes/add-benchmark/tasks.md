## 1. Benchmark script

- [ ] 1.1 Add Locust as a development dependency; verify `uv run locust --version` works
- [ ] 1.2 Write the load step; verify the first and the last record can be read
- [ ] 1.3 Write workloads A and B with zipfian keys; verify with a short run that the read/update ratio matches and that a few keys get most requests

## 2. Local run

- [ ] 2.1 Run workloads A and B with 1, 10, 50, and 100 users, 3 minutes each; verify 8 results with no failures are saved

## 3. AWS run

- [ ] 3.1 After `add-app-stack` is implemented, run the load step and the 8 runs from a task in the client security group; verify 8 results are saved in the repository with the task sizes

## 4. Documentation

- [ ] 4.1 Add the benchmark steps to `README.md`; verify by following them
