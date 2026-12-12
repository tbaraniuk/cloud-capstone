# Дашборд CloudWatch `capstone`

Дата: 2026-12-11. Регіон: eu-north-1. Діапазон: 3 год.

![Heartbeat, Rows, запити, помилки, затримка](images/dashboard-1.png)

![Затримка, replication lag, failed write quorums і read repairs](images/dashboard-2.png)

## Під час бенчмарку

Той самий дашборд і алярми під час запуску Locust з Fargate, час у UTC
(остання відмітка алярму 23:47:27).

Алярми: `capstone-coordinator-p99-latency` у стані In alarm (з 2026-12-10
23:47:27 UTC), решта 7 у стані OK.

![Алярми](images/alarms-benchmark.png)

![Дашборд під час бенчмарку, верх](images/dashboard-benchmark-1.png)

![Дашборд під час бенчмарку, низ](images/dashboard-benchmark-2.png)

## Алярм при видаленні репліки

Сервіс `shard-2-c` (репліка shard-2) видалено вручну о 02:05 EET. Лідер
записав `follower_expired`. `capstone-node-down-shard-2-follower` перейшов з
OK в ALARM о 2026-12-11 00:08:08 UTC, і CloudWatch виконав дію
`capstone-alarms` (SNS topic) успішно. Одночасно `capstone-coordinator-p99-latency`
повернувся в OK (00:08:27 UTC).

![Алярми, node-down-shard-2-follower в ALARM](images/alarm-follower-down.png)
