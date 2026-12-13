# Вивід координатора, лідера і реплік

Два канали: логи (JSON, `/capstone/app` у CloudWatch Logs) і метрики (EMF
(Embedded Metric Format), namespace `Capstone`). Метрики не проходять через
logger, це окремі рядки на stdout.

Усі рядки логу мають `timestamp`, `level`, `event` і `details`. Рядок, який
виник під час запиту, має ще `trace_id`. Рядок запиту (`event = request`)
має `status` і `details.method`, `details.path`.

## Логи: події

| Подія | Рівень | Хто пише | Коли |
|---|---|---|---|
| `request` | INFO | усі | кожен HTTP-запит |
| `server` | | усі | рядок uvicorn або бібліотеки |
| `shard_registered` | INFO | координатор | лідер повідомив шард, свого лідера і своїх реплік |
| `shard_joined` | INFO | координатор | фонова задача `join-shard` перенесла рядки і додала шард у кільце |
| `table_created` | INFO | координатор | зареєстровано таблицю |
| `report_failed` | ERROR | лідер | `register-shard` не вдався |
| `join_failed` | ERROR | лідер, координатор | міграція чи запит `join-shard` не вдалися; лідер повторює запит через 2 с |
| `catch_up_started` | INFO | лідер | лідер втратив диск і бере те, чого бракує, з репліки |
| `catch_up_failed` | ERROR | лідер | запит до репліки під час відновлення не вдався |
| `catch_up_finished` | INFO | лідер | відновлення завершено, `details.offset` |
| `quorum_failed` | ERROR | лідер | запис не набрав W підтверджень, `details.offset` |
| `follower_expired` | WARNING | лідер | репліка давно не робила запит, `details.follower` |
| `fetch_failed` | ERROR | репліка | запит до лідера не вдався, повтор через 1 с |
| `snapshot_installed` | INFO | репліка | отримала знімок від лідера, `details.offset` |

## Метрики

Виміри: `role` (`coordinator`, `leader`, `follower`, `standalone`) і `shard`
(`shard-1`, `shard-2`, у координатора `-`).

| Метрика | Одиниця | Хто | Коли |
|---|---|---|---|
| `Requests` | Count | усі | кожен запит |
| `Errors` | Count | усі | 1, якщо статус >= 500 |
| `Latency` | Milliseconds | усі | кожен запит |
| `Heartbeat` | Count | усі | кожні 10 с (`METRICS_INTERVAL`), навіть без запитів |
| `Rows` | Count | лідер, репліка | кількість записів у шарді, з тим самим інтервалом |
| `ReplicationLag` | Count | лише лідер | журнал лідера мінус найменший офсет із відомих реплік |
| `QuorumFailures` | Count | лідер | разом із `quorum_failed` |
| `ReadRepairs` | Count | координатор | read repair: координатор попросив лідера підтвердити новіший запис |

## Що видно в AWS (запуск 2026-12-11)

Події, що з'явилися під час розгортання і навантаження: `shard_registered`,
`shard_joined`, `table_created`, `catch_up_started`, `catch_up_finished`,
`report_failed`, `join_failed`, `catch_up_failed`, `fetch_failed`. Помилки
`report_failed` і `join_failed` на старті мали текст
`ConnectError('[Errno -2] Name or service not known')`: лідер стартував
раніше, ніж ім'я координатора з'явилося в Cloud Map.
Метрики `QuorumFailures`, `ReadRepairs` і події `quorum_failed`,
`follower_expired`, `snapshot_installed` не з'являлися.
