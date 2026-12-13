# ADR-0015: Ops agent

- **Milestone:** M5 — Preparing for production

## Glossary

- **Ops agent:** a language model that reads the metrics of the store, decides
  what to look at, and proposes an action with the reasoning behind it.
- **Tool:** a function that the model asks our code to call. The model does
  not run it, our code does.
- **Bedrock:** the AWS service that runs language models. A call is signed
  with IAM, and the price is per token.
- **Step Functions:** the AWS service that runs a workflow of steps and keeps
  the record of each step. We use the Standard type.
- **Task token:** a value that Step Functions gives to a step that waits. The
  workflow continues when someone returns the token with a result, for
  example "approve" or an answer. If nobody returns it before the timeout,
  the step fails.
- **Executor:** the Lambda function that changes the number of running
  shards. It is the only code that does this.
- **History file:** `history.json` in S3. It holds the messages of the user,
  the proposals, the questions, the decisions, and the entry that waits, if
  any. The waiting entry holds the task token.
- **EventBridge Scheduler:** the AWS service that starts something on a
  fixed schedule.
- **SNS (Simple Notification Service):** the AWS service that takes a message
  and delivers it to everyone subscribed to a topic. A CloudWatch alarm uses
  it to say that it fired.
- **Lambda function:** our code that AWS runs on demand, with no server to
  manage.
- **Cognito, JWT (JSON Web Token):** the AWS login service and the signed
  token it gives. See [ADR-0016](0016-user-access.md).
- **Scope:** a word inside a JWT that says what the holder may call. A route
  of the gateway can accept only some scopes.
- **`client_credentials`:** a Cognito login for a program, not a person. The
  program sends its client id and secret and gets a JWT.

## Context

M5 asks for an agent that reads the alerts and the metrics and proposes an
action (rebalance, scale up, scale down) with the reasoning. The scaling
itself is decided by Application Auto Scaling
([ADR-0014](0014-autoscaling-mechanism.md)), and the ops agent is a separate
process with its own rights ([ADR-0010](0010-agent-boundaries.md)). We must
decide what the agent is, what starts it, where it keeps what it saw before,
and what it may do.

## Decision

- **Model:** Bedrock.
- **Shape:** an agent loop with tools. The model chooses which tool to call
  next and stops with `propose_action` or `finish`. The loop has a cap on the
  number of steps.
- **Tools:**
  - `get_metrics`: reads CloudWatch for a metric and a time window, for the
    coordinator or one shard.
  - `get_shard_state`: shards, their desired and running counts, and the
    recent scaling actions of Application Auto Scaling.
  - `read_history`: reads the history file.
  - `ask_user`: ends the run with a question. See "Asking the user".
  - `propose_action`: ends the run with an action (add a shard, remove a
    shard, rebalance) and the reasoning with the metric values.
  - `finish`: ends the run with "nothing to do" and a note.
- **What starts it:** EventBridge Scheduler on a fixed interval, and a message
  from the user. Both start the same Step Functions execution. One execution
  is one tick.
- **Where it runs:** Step Functions runs the tick. A Lambda function runs the
  agent loop inside it. Every model message and tool call goes to a trace in
  S3.
- **History:** the history file. A tick reads it first. If a proposal or a
  question waits, the tick ends without a model call. The waiting entry holds
  the task token, so the user reads the action or the question and takes the
  token from the same place.
- **What it may do:** the model can only read and propose. After
  `propose_action`, the workflow checks the action in the executor (minimum
  and maximum number of shards, cooldown), then waits for a task token. The
  user returns the token with `send-task-success` and `{"decision": "approve"}`
  or `{"decision": "reject"}`. The executor runs only the exact approved
  action. The user does this with the buttons of a Telegram bot. The AWS CLI
  stays as a fallback.
- **Telegram:** the bot is the channel to read proposals and questions and to
  answer. A webhook Lambda function behind its own API Gateway HTTP API acts
  on a request only if it has the secret header of Telegram and a `chat_id`
  from the allowlist. A button holds the id of the history entry, not the
  task token, and the function takes the token from the history file. A
  button of an old entry does nothing. The token of the bot is in SSM Parameter Store
  (SecureString), which costs nothing and has no rotation we need.
- **Menu:** the bot has buttons Shards, Metrics, Scaling actions and Tables.
  A button only reads. The first three read ECS and CloudWatch with the
  rights of the webhook function. Tables calls `/list-tables` on the gateway
  of [ADR-0016](0016-user-access.md) with a JWT of the bot's own Cognito
  client (`client_credentials`). Its scope is accepted only by `/list-tables`.
  The person is identified by the `chat_id` allowlist.
- **Timeout:** every wait for a token has a timeout, a parameter of the
  template. If the user does not answer in time, the execution closes by
  itself and the entry in the history file is marked `expired`. The next tick
  calls the model again.
- **Executor:** the same Lambda function as the one behind the `PATCH`
  endpoint of [ADR-0014](0014-autoscaling-mechanism.md). Application Auto
  Scaling and the agent both change shards through it, so they share the
  minimum, the maximum, and the cooldown.
- **Messages of the user:** a message is a request, not a fact. The model must
  support its action with metric values, and the executor checks the action
  whatever the model or the user said. A message that arrives while a
  proposal or a question waits is only added to the history file, and the
  model is not called. It is not the answer to a question. In Telegram only a
  reply to the message of the question is an answer. Other text is a message.
- **Asking the user:** `ask_user` saves the question in the history file as
  waiting, and the workflow waits for a task token like it does for a
  proposal. The user answers with `send-task-success` and
  `{"answer": "..."}`. The answer is saved in the history file, and the
  workflow goes back to the agent loop, which reads the question and the
  answer from the file.
- **If the model is not available:** no proposal is made, and the error goes
  to the trace. Scale up by Application Auto Scaling does not depend on the
  model and continues.

## Who changes shards

```mermaid
flowchart LR
    alarm[p99 alarm] --> aas[Application Auto Scaling]
    aas -->|PATCH| exec
    agent[Ops agent proposal] -->|user approves| exec
    exec["Executor<br/>minimum, maximum, cooldown"] -->|UpdateService| ecs[ECS services of the shard]
```

## One tick

```mermaid
flowchart TD
    start["EventBridge Scheduler<br/>or message of the user"] --> read[Read the history file]
    read --> waits{"Proposal or question<br/>waits?"}
    waits -->|yes| stop1[Add the message if there is one, end, no model call]
    waits -->|no| loop["Lambda: agent loop<br/>(cap on steps)"]
    loop --> result{Result}
    result -->|finish| stop2[End with a note]
    result -->|ask_user| askwait[Save the question with the token, wait]
    result -->|propose_action| check[Executor checks the action]
    check -->|refused| stop3[End]
    check -->|ok| wait[Save the proposal with the token, wait]
    askwait --> user{User}
    wait --> user
    user -->|answer| loop
    user -->|reject| stop4[Record the decision, end]
    user -->|approve| run[Executor runs the approved action]
    user -->|timeout| stop5[Mark expired, end]
```

## Consequences

- The proposal is as good as the model. A wrong reasoning is possible, and
  nothing in the code checks it. This is why a human approves, and why the
  executor checks the action itself.
- The model reads text from the user and from the history as it is. Only
  numbers from CloudWatch go in. Alarm descriptions and log lines do not.
- The user must read the exact action in the proposal. The approval covers
  that action and nothing else.
- Two actors can change shards: Application Auto Scaling and the agent. The
  executor serialises them with the cooldown. The agent can still propose a
  shard that AWS just added, so it reads the recent scaling actions.
- The agent sees the metrics on every tick, so a slow change that never
  crosses an alarm threshold, for example the rows of one shard growing faster
  than the others, can be seen.
- Every tick costs tokens, also when everything is fine. A quiet tick should
  need few steps, and a bad tick more. While a proposal or a question waits,
  there is no model call.
- The history file has no append. A write is read, change, write, so two runs
  at the same time can lose an entry. A waiting proposal or question stops new scheduled
  ticks, but a message of the user that arrives during a tick can still
  collide with it.
- After the answer the loop runs again and does not remember the reasoning of
  the run that asked. It has only what the history file and the trace hold.
- While the user is away the execution stays open. Standard is billed per
  state transition, not per time, so the wait costs nothing. A stale approval
  is limited by the timeout. The executor checks the minimum, the maximum and
  the cooldown again, but not whether the load is still high.
- A shard can be added but not removed. Removing a shard deletes its data, so
  the keys must move first ([ADR-0014](0014-autoscaling-mechanism.md)). The
  executor refuses `remove_shard` until rebalancing exists.
- The metrics and the reasoning go to Telegram, outside AWS. Telegram bots
  have no end-to-end encryption. This is accepted, because the data are the
  metrics of the shards.
- The webhook URL is public, and it can approve a change of the shards. The
  secret header and the allowlist of `chat_id` stop other callers, and the
  executor checks the action again whoever approved it. Whoever has the token
  of the bot can write as the bot, but can not approve without these two.
- Cognito sees the bot, not the person. The gateway logs show that the bot read
  the tables, and the `chat_id` of the person is only in the logs of the
  webhook. A leaked client secret gives a token that `/list-tables` accepts and
  every other route refuses.
- Not checked: that the model we need is enabled in the region of the stack.

## Considered options

### Where the model runs

1. Bedrock.
2. Llama on an EC2 instance.
3. The Anthropic API called from the Lambda function.

**Option 1: Bedrock** (chosen)

- Pros:
  - The call is signed with IAM, so there is no key to store.
  - Nothing is paid while no call is made.
  - There is no instance to keep alive: if our code fails, only the
    function fails.
- Cons:
  - The data leaves the VPC for Bedrock, inside AWS.
  - The model must be enabled in the region, and calls are limited by a
    quota.

**Option 2: Llama on an EC2 instance**

- Pros:
  - The data does not leave the VPC.
  - The model is ours.
- Cons:
  - The instance costs money by the hour, also when nobody asks.
  - If the instance is down, there is no reasoning, and we must watch it.
  - A small model keeps a JSON format worse than a large one.
  - Drivers, updates, and the download of the weights are ours. The licence
    of Llama must be accepted on Hugging Face.

**Option 3: The Anthropic API called from the Lambda function**

- Pros:
  - The same model family as in Bedrock, with no model access to enable.
- Cons:
  - A key must be stored in Secrets Manager.
  - The request leaves AWS, so IAM does not control it.

### Shape of the agent

1. A fixed workflow with one model call.
2. An agent loop with tools.

**Option 1: A fixed workflow with one model call**

The code loads the metrics, the model answers once with an action, and the
code continues.

- Pros:
  - Each step is fixed, so a run is easy to predict.
  - The cost of a tick is one model call.
- Cons:
  - The model sees only what the code loaded. It can not ask for the CPU of
    the coordinator when the p99 is high.
  - It can not ask the user a question.
  - The model only fills in an answer, so there is little reasoning to show.

**Option 2: An agent loop with tools** (chosen)

- Pros:
  - The model decides what to look at. A quiet tick can stop after one
    metrics call, and a bad tick can compare the coordinator and the shards.
  - The model can ask the user, and can disagree with a message of the user.
- Cons:
  - The number of model calls per tick is not fixed, so the cost and the
    time vary. The loop needs a cap.
  - A run is harder to predict, so the trace is needed to see why the model
    chose an action.

### Where the loop runs

1. Each model call and each tool call is a Step Functions state.
2. One Lambda function runs the loop inside a Step Functions state.

**Option 1: Each call is a state**

- Pros:
  - The Step Functions console shows every model call and every tool call.
- Cons:
  - The loop is written in the state-machine language, and the messages of
    the model pass through the state data.

**Option 2: One Lambda function runs the loop** (chosen)

- Pros:
  - The loop is Python that we can run and test on a laptop with fake tools.
  - Step Functions still gives the schedule, the wait for approval, and the
    record of the steps around the loop.
- Cons:
  - The console shows the loop as one state. The detail is in the trace in
    S3, which we write.

### What starts the agent

1. The alarm, through SNS (Simple Notification Service).
2. A fixed schedule (EventBridge Scheduler) and a message of the user.

**Option 1: The alarm, through SNS**

- Pros:
  - The model is called only when an alarm fires.
  - The alarms and the SNS topic already exist.
- Cons:
  - It sees only what already crossed a threshold.
  - An alarm that changes state many times calls the model many times.
  - The user can not start it to ask a question.

**Option 2: A fixed schedule and a message of the user** (chosen)

- Pros:
  - It sees a slow change that never crosses a threshold.
  - The user can start a run at any time.
- Cons:
  - The model is called on every tick, also when everything is fine. Every
    5 minutes is 288 runs a day, and each costs tokens.

### Where the history lives

1. A JSON file in S3.
2. A DynamoDB table.

**Option 1: A JSON file in S3** (chosen)

- Pros:
  - It can be read and edited with `aws s3 cp`. A test starts from a history
    written by hand.
  - The same code can read a local file on a laptop.
- Cons:
  - S3 has no append. A write is read, change, write, so two writers can lose
    an entry.
  - A Lambda function is needed to load and save it.

**Option 2: A DynamoDB table**

- Pros:
  - `PutItem` and `Query` are direct Step Functions calls, with no Lambda.
  - A write is atomic for one item.
- Cons:
  - It is harder to read and to edit by hand than a file.

### How the agent asks the user

1. The run ends, and the answer starts a new run.
2. The execution waits for a task token.

**Option 1: The run ends and the answer starts a new run**

- Pros:
  - No execution is open while the user is away.
- Cons:
  - Nothing closes the question if the user never answers. The next tick must
    compare the age of the question with a limit.
  - A message of the user can be an answer or a new request, and the code must
    decide which.
  - It needs its own path, different from the wait for a proposal.

**Option 2: The execution waits for a task token** (chosen)

- Pros:
  - The same wait, timeout and record of the decision as for a proposal.
  - Step Functions closes the execution at the timeout, so no code compares
    ages.
  - The answer comes with the token, so a message of the user is never taken
    for an answer.
  - The Lambda function does not wait: it ends, and Step Functions waits.
- Cons:
  - The execution stays open while the user is away. It costs nothing, but it
    shows as running.
  - The loop that continues after the answer does not remember the old
    reasoning, only the history file and the trace.

### How the user talks to the agent

1. The AWS CLI.
2. A chat client in the terminal.
3. A web page behind the gateway of [ADR-0016](0016-user-access.md).
4. A Telegram bot.

**Option 1: The AWS CLI**

- Pros:
  - Nothing new to build.
- Cons:
  - The user copies a long task token from the history file by hand, and an
    error in the JSON ends in the timeout.

**Option 2: A chat client in the terminal**

- Pros:
  - It shows the trace and sends the token with the AWS rights of the user.
- Cons:
  - It works only on the machine that has the AWS keys.

**Option 3: A web page behind the gateway**

- Pros:
  - It uses the Cognito login that already exists.
- Cons:
  - We must build and keep a page, and a function with the right to return
    the task token.

**Option 4: A Telegram bot** (chosen)

- Pros:
  - It works from a phone, and the proposal comes to the user with buttons.
  - Telegram keeps the message, so the proposal is not lost.
- Cons:
  - The data leave AWS.
  - A public webhook and a token of the bot must be protected.
  - The task token is too long for a button, so the button holds an id and the
    function looks up the token.

### How the bot reads the tables

1. The webhook function calls the coordinator directly.
2. The bot logs in to Cognito as a program and calls the gateway.
3. The person logs in to Cognito from Telegram.

**Option 1: Directly to the coordinator**

- Pros:
  - No Cognito client and no token to cache.
- Cons:
  - The function must run in the VPC.
  - The coordinator has a second entry, protected only by a security group. A
    wrong rule opens it to the VPC.
  - The gateway logs do not show these reads.

**Option 2: The bot logs in as a program** (chosen)

- Pros:
  - Every reader of the data, MCP and the bot, goes through the gateway: one
    check of the token, one set of logs.
  - A scope limits the bot to `/list-tables`.
  - The function stays outside the VPC.
- Cons:
  - Another Cognito client, a resource server, and a secret in SSM.
  - The function keeps the token until it expires.
  - Cognito sees the bot, not the person.

**Option 3: The person logs in**

- Pros:
  - Cognito knows who asked.
- Cons:
  - Telegram has no browser login. A password typed in the chat stays in the
    chat history.
  - Tokens must be stored per `chat_id`, and Cognito login needs a redirect
    page.

### What the model may do

1. Propose only.
2. Propose, and the executor runs it after approval.
3. The model calls the tool that changes shards itself, after the user
   confirms.

**Option 1: Propose only**

- Pros:
  - The model has no right to act.
- Cons:
  - The human makes the change by hand.

**Option 2: Propose, and the executor runs it after approval** (chosen)

- Pros:
  - The model has no right to act, so text in the request can not start an
    action.
  - The executor checks the action (minimum, maximum, cooldown) and runs
    exactly what was approved.
  - The same executor serves Application Auto Scaling.
- Cons:
  - The wait for approval and the executor are ours to build.

**Option 3: The model calls the tool after confirmation**

- Pros:
  - The model fills in the call itself, and the human sees the exact call.
- Cons:
  - Text in the request can reach a tool call, and only the human stops it.
  - The call has the rights of whoever confirms, which is more than changing
    one service needs.
