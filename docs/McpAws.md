# Перевірка MCP-сервера на AWS

Дата: 2026-12-11. Регіон: eu-north-1. Стек `capstone` з репліками шардів.

> **Застаріло як основний шлях.** Це перевірка через тунель SSM. Користувачі
> тепер ходять через API Gateway з логіном Cognito: MCP-сервер стоїть на AWS як
> окремий сервіс за `POST <ApiUrl>/mcp`, токен видає Cognito, а тунель лишається
> лише для налагодження координатора (ADR-0016). Актуальний шлях і перевірка:
> [RemoteAccess.md](RemoteAccess.md). Нижче те, що було зроблено через тунель, і
> результати перевірки інструментів, які від шляху не залежать.

Терміни:

- MCP (Model Context Protocol): протокол, яким агент викликає інструменти
  сервера. Тут сервер `capstone-store` дає `create`, `read`, `exists`, `delete`, `create_table`, `list_tables`.
- stdio: транспорт MCP, клієнт запускає процес і читає його stdout як рядки
  JSON-RPC.
- SSM (AWS Systems Manager) Session Manager: канал, яким ECS Exec відкриває
  shell у контейнері. Той самий канал вміє прокидати порт.
- pty (pseudo-terminal): термінал, який Session Manager виділяє в контейнері.

## Як підключитися до координатора через тунель (налагодження)

Координатор стоїть у приватній підмережі, публічної адреси немає. MCP-сервер
працює локально (stdio) і йде до координатора через тунель SSM до client task.

Потрібно:

- Локально `session-manager-plugin` (окремий пакет AWS, `aws` без нього не
  відкриє сесію).
- Право `ssm:StartSession` у користувача AWS на задачі кластера й на документ
  `AWS-StartPortForwardingSessionToRemoteHost`. Без нього запит відхиляється з
  `AccessDeniedException`.
- Запущений client task (`capstone-client`) з `--enable-execute-command`.

Запуск client task:

```bash
aws ecs run-task --cluster <кластер> --task-definition capstone-client:5 \
  --launch-type FARGATE --enable-execute-command \
  --network-configuration 'awsvpcConfiguration={subnets=[<приватна підмережа>],securityGroups=[<client security group>],assignPublicIp=DISABLED}'
```

Тунель `localhost:8000` до координатора (`runtimeId` береться з
`aws ecs describe-tasks`):

```bash
aws ssm start-session --target ecs:<кластер>_<task-id>_<runtime-id> \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters host=coordinator.capstone.local,portNumber=8080,localPortNumber=8000
```

Порт `8000` збігається з `COORDINATOR_URL` у конфігурації `capstone-store`,
тому конфігурація і код сервера не змінювалися.

![Конектор `capstone-store` (Desktop, Local) увімкнений у десктопному додатку](images/mcp-connector.png)

## Чому не stdio через ECS Exec

Запуск `aws ecs execute-command --interactive --command "python -m capstone.mcp_server"`
як MCP-сервера не працює. Спостерігалося:

- Сервер усередині контейнера працює: на `initialize`, `tools/list` і виклик
  `read` він відповідав коректним JSON-RPC.
- Плагін Session Manager пише в stdout службові рядки (`The Session Manager
  plugin was installed successfully…`, `Starting session with SessionId…`).
  Вони не JSON-RPC.
- З pty вхідні рядки повертаються ехом у stdout. Ехо запиту `initialize` клієнт
  прочитав би як запит від сервера.
- Коли stdin закривається раніше, ніж сервер відповів, відповідь на виклик
  інструмента не приходить (`Connection closed`), а сесія завершується з
  `Cannot perform start session: EOF`.

Поведінку Claude Code із такими рядками в stdout не перевіряли.

## Результати

Усі виклики йшли через MCP-інструменти `capstone-store` в Claude Code, через
тунель на `localhost:8000`, до таблиці `mcp_check` (`partition_key` `id`, без
sort key).

| Перевірка | Результат |
|---|---|
| `read` неіснуючої таблиці `no_such_table` | помилка інструмента `404: {"detail":"unknown table"}` |
| `exists` до створення | `{"exists": false}` |
| `create` запису `{"id": "1", …}` | `{}` |
| `exists` після створення | `{"exists": true}` |
| `read` | `{"record": {"id": "1", …}}`, той самий запис |
| `delete` | `{}` |
| `read` після видалення | помилка інструмента `404: {"detail":"record not found"}` |
| `exists` після видалення | `{"exists": false}` |

![Виклики інструментів `capstone-store` в Claude Code: невдалий `read`, `exists`, `create`](images/mcp-tool-calls.png)

Агент бачить помилку координатора як результат інструмента з `isError`, а не
як збій сервера. `GET /ready` координатора через той самий тунель: 200,
`{"ready": true}`, тобто в кільці є хоча б один шард.

## Що не перевірено

Тунель веде лише до координатора, і MCP-інструменти ходять лише через нього.
Без доступу до AWS або до шарда напряму не перевірялося:

- Чи запис лежить на шардах і на скількох копіях. Для цього потрібен запит до
  самого шарда (`POST /get` або `/scan`), тобто тунель до його адреси в Cloud Map
  або `ECS Exec` у контейнер шарда.
- Стан сервісів і задач ECS шардів `Shard1A`–`Shard1C` і `Shard2A`–`Shard2C`
  (`aws ecs describe-services`). Раніше в кластері бачили 7 сервісів і 7 задач,
  у цій перевірці їх не оновлювали.
- Чи якась перевірка MCP узагалі потрібна на рівні шарда: це не визначено.
