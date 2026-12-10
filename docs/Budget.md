# Budget

For 2 shards we need two EC2 instances. I have used calculator.aws for discovering the plans of budget for a month. We assume our instances would work all month.

For experiment I choose 2 t3.large instances with 2 vCPUs, 8 GiB Memory. On-demand monthly cost -- 121.47/Month.

![alt text](image.png)
![alt text](image-1.png)



## Fargate (M3, replicas)

Checked 2026-12-10, region eu-north-1, with `aws service-quotas list-service-quotas --service-code fargate`.

| Quota | Default | Applied to this account |
|---|---|---|
| Fargate On-Demand vCPU resource count | 6 | 30 (adjustable) |
| Fargate On-Demand Sustained Launch Rate | 20 | 20 |

Fargate limits by vCPU, not by number of tasks.

| Tasks | Each | vCPU | Memory |
|---|---|---|---|
| coordinator, 2 leaders, 6 followers | 0.5 vCPU, 1 GiB | 4.5 | 9 GiB |
| client (run-task, temporary) | 0.25 vCPU, 0.5 GiB | 0.25 | 0.5 GiB |
| Locust benchmark (temporary) | 1 vCPU, 2 GiB | 1 | 2 GiB |

The peak is 5.75 vCPU of 30. With the default quota (6) it would be at the
edge, so the applied value matters.

Compute for a month of 730 h with nine tasks always running: 4.5 vCPU x 730 h
= 3285 vCPU-hours and 9 GiB x 730 h = 6570 GiB-hours. The cost is these two
numbers times the eu-north-1 prices of Fargate Linux/x86 per vCPU-hour and per
GiB-hour (to fill in from calculator.aws).
