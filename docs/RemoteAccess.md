# Віддалений доступ до сховища: API Gateway, Cognito, MCP

Рішення описане в [ADR-0016](../adrs/0016-user-access.md), вимоги в
`openspec/changes/add-remote-access/`. Цей файл пояснює, як усе працює, як це
було перевірено на живому стеку і як перевірити самому.

## Словник

- **JWT (JSON Web Token):** підписаний токен, який Cognito видає після логіну.
  Живе одну годину. Gateway перевіряє підпис і термін дії.
- **ID-token / access-token:** два токени, які дає Cognito. Gateway налаштований
  на `audience = ClientId`, а це поле є лише в **ID-token**. Access-token буде
  відхилений з 401.
- **VPC link:** приватне з'єднання від API Gateway у VPC. Координатор і MCP не
  мають публічних адрес.
- **Cloud Map, SRV-запис:** Cloud Map зберігає адреси задач ECS за іменем.
  SRV-запис містить ще й порт, а gateway його потребує.
- **MCP (Model Context Protocol):** протокол, яким AI-клієнт викликає
  інструменти. Тут це 6 інструментів над API координатора.

## Як це працює

```
користувач ─ логін ─► Cognito ─ JWT ─► користувач
користувач ─ запит + JWT ─► API Gateway (HTTPS, перевіряє JWT)
                               │ VPC link + Cloud Map (SRV)
                               ├─► /create /read /exists /delete /create-table /list-tables ─► координатор :8080
                               └─► /mcp ─► MCP-сервер :8000 (2 задачі) ─► координатор
```

- Єдиний публічний вхід: HTTP API (`iac/gateway.yaml`). Адреса береться з
  виходу стеку `ApiUrl`.
- Логін: Cognito user pool (`iac/auth.yaml`). Користувачів створює лише
  адміністратор, самореєстрації немає.
- Gateway маршрутизує лише 7 шляхів, усі `POST` і всі з перевіркою JWT. Шляху
  за замовчуванням немає, тому `/register-shard`, `/join-shard`, `/health` та
  решта дають 404 від самого gateway і до координатора не доходять.
- MCP-сервер: окремий ECS-сервіс (2 задачі, той самий образ, команда
  `python -m capstone.mcp_server`, `MCP_TRANSPORT=http`). Працює з
  `json_response` і `stateless_http`, тож сесій немає і будь-яка задача
  обслуговує будь-який виклик. Сам токен не перевіряє: його security group
  приймає лише VPC link.
- Ліміт на stage: 50 запитів/с, burst 100.

## API

Усі запити: `POST`, `Content-Type: application/json`,
`Authorization: Bearer <ID-token>`. Тіло й відповідь координатора проходять
через gateway без змін.

| Шлях | Тіло | Відповідь |
|------|------|-----------|
| `/create-table` | `{"name":"orders","partition_key":"user_id","sort_key":"created_at"}` (`sort_key` необов'язковий) | `{}` |
| `/create` | `{"table":"orders","record":{"user_id":"42","created_at":"2026-12-04","total":10}}` | `{}` |
| `/read` | `{"table":"orders","key":{"user_id":"42","created_at":"2026-12-04"}}` | `{"record":{...}}` |
| `/exists` | як у `/read` | з координатора |
| `/delete` | як у `/read` | з координатора |
| `/list-tables` | `{}` | `{"tables":[...]}` |
| `/mcp` | JSON-RPC MCP | JSON-RPC |

Помилки gateway: 401 (немає, прострочений або чужий токен) і 404 (шлях не
маршрутизується). Помилки координатора проходять як є, наприклад 404
`{"detail":"unknown table"}`.

### MCP на `/mcp`

Потрібен заголовок `Accept: application/json, text/event-stream`, інакше
MCP-сервер відхилить запит. Підтримується лише `POST`: `GET /mcp` (потік SSE)
gateway не маршрутизує і відповідає 404. Для stateless-режиму це не заважає.

Інструменти: `exists`, `create`, `read`, `delete`, `create_table`,
`list_tables`. Виклик: `tools/call` з `params.name` і `params.arguments`, які
мають ту саму форму, що тіла API вище.

## Як це розгорталося (локально)

Деплой за README іде лише з GitHub Actions, а образу з новим кодом (режим
`MCP_TRANSPORT`) у ghcr ще немає, бо код не закомічений. Тому локально:

1. Репозиторій ECR `capstone-local`, збірка образу `docker build`, пуш
   і дайджест через `aws ecr describe-images`.
2. Бакет `capstone-cfn-templates-<account-id>` і
   `aws cloudformation package --template-file iac/root.yaml ...`.
3. `aws cloudformation deploy --stack-name capstone --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND`
   з параметрами `ImageRepository` (адреса ECR), `ImageDigest` і `ImageTag`.

Результат: `CREATE_COMPLETE`, 8 ECS-сервісів (координатор, 6 реплік шардів,
MCP 2/2). ECR-репозиторій і бакет створені поза стеком, `delete-stack` їх не
видаляє.

## Як це перевірялося

Шлях: Cloud Map, потім gateway без токена й з токеном, потім MCP.

1. **SRV.** `aws servicediscovery discover-instances --namespace-name capstone.local
   --service-name coordinator` повернув IP і порт 8080. Для `mcp` повернув два
   екземпляри на порту 8000.
2. **Логін.** Створено користувача в пулі, паролю задано `admin-set-user-password
   --permanent`, токен отримано `initiate-auth` з `USER_PASSWORD_AUTH`. Взято
   `IdToken`. Після `add-ops-agent` шлюз вимагає scope `openid`, і такий токен
   не проходить: див. «Як перевірити самому».
3. **Gateway без токена** `POST /read`: 401. З підробленим токеном: 401.
4. **Не маршрутизовані шляхи** `/register-shard`, `/join-shard`, `/health` із
   дійсним токеном: 404. У логах координатора (`/capstone/app`, потік
   `coordinator`) після цих запитів немає `register-shard`. Є лише дві записи
   зі старту шардів, на кілька хвилин раніше.
5. **Дані.** `/create-table`, `/create`, `/read`: запис повертається такий
   самий. `/read` у неіснуючій таблиці: 404 `unknown table`. `/list-tables` до
   створення дав `{"tables":[]}`.
6. **MCP.** `tools/list` повернув 6 інструментів. `tools/call` для `create` і
   `read` повернув запис. `POST /mcp` без токена: 401.
7. **Дві задачі MCP.** 49 викликів одного клієнта (один токен) з логів
   `/capstone/app`, потоки `mcp/mcp/<task-id>`: 31 і 18 запитів на двох
   різних задачах.
8. **Правила мережі.** Security group MCP має один вхід: порт 8000 від групи
   VPC link. Прямий доступ з іншої задачі не пробувався, перевірено лише
   правила.

Не перевірено: прострочений токен (потрібна година очікування) і бенчмарк-стек
на новому SRV-записі.

## Як перевірити самому

Усі команди з `AWS_REGION=eu-north-1` і обліковими даними, які можуть читати
стек і керувати Cognito.

```bash
export AWS_REGION=eu-north-1
out() { aws cloudformation describe-stacks --stack-name capstone --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
API=$(out ApiUrl); POOL=$(out UserPoolId); CID=$(out ClientId); TOKEN_URL=$(out TokenUrl)
```

Користувач і токен. Пароль має відповідати політиці пулу (великі, малі літери,
цифри, символи):

```bash
aws cloudformation describe-stacks --stack-name capstone --query 'Stacks[0].StackStatus'
aws cognito-idp admin-create-user --user-pool-id "$POOL" --username me@example.com --message-action SUPPRESS
aws cognito-idp admin-set-user-password --user-pool-id "$POOL" --username me@example.com --password '<ваш-пароль>' --permanent
```

Токен. Кожен маршрут вимагає scope `openid`, тому потрібен access-токен
hosted login, а не `IdToken` і не токен `initiate-auth` (у ньому немає
`openid`). Відкрийте `LoginUrl` у браузері й увійдіть. Браузер перейде на
`http://localhost/callback?code=<code>`, сторінка не завантажиться, скопіюйте
`<code>` з адресного рядка (код діє один раз):

```bash
echo "$(out LoginUrl)"
TOKEN=$(curl -s -X POST "$TOKEN_URL" -d grant_type=authorization_code -d client_id="$CID" -d redirect_uri=http://localhost/callback -d code=<code> | jq -r .access_token)
```

Без токена й з токеном:

```bash
curl -i -X POST "$API/list-tables" -d '{}'
curl -i -X POST "$API/list-tables" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{}'
```

Дані:

```bash
curl -X POST "$API/create-table" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{"name":"orders","partition_key":"user_id","sort_key":"created_at"}'
curl -X POST "$API/create" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{"table":"orders","record":{"user_id":"42","created_at":"2026-12-04","total":10}}'
curl -X POST "$API/read" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{"table":"orders","key":{"user_id":"42","created_at":"2026-12-04"}}'
```

Кластерні шляхи (очікується 404):

```bash
curl -i -X POST "$API/register-shard" -H "Authorization: Bearer $TOKEN" -d '{}'
```

MCP:

```bash
curl -s -X POST "$API/mcp" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
curl -s -X POST "$API/mcp" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"read","arguments":{"table":"orders","key":{"user_id":"42","created_at":"2026-12-04"}}}}'
```

MCP-клієнт (Claude Code), токен вставляється в заголовок, і живе він годину:

```bash
claude mcp add --transport http capstone-remote "$API/mcp" --header "Authorization: Bearer $TOKEN"
```

Логи MCP по задачах (для перевірки, що обидві працюють):

```bash
aws logs filter-log-events --log-group-name /capstone/app --log-stream-name-prefix mcp \
  --filter-pattern '"POST /mcp"' --query 'events[].logStreamName' --output text | tr '\t' '\n' | sort | uniq -c
```

Токен прострочується через годину, тоді запит знову дає 401, а новий токен
отримується повторним логіном і обміном коду.

## Обмеження

- Будь-який користувач із дійсним токеном має всі шість інструментів, зокрема
  `delete` і `create_table`, на всіх таблицях.
- Викрадений токен діє до кінця години, скасувати його раніше нічим.
- Повного OAuth-discovery для MCP-клієнтів немає: токен вставляється вручну.
- SSM-тунель і client-task лишаються в шаблонах лише для налагодження
  координатора.
