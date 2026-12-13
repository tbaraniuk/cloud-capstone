## Why

M5 asks for an agent that reads the alerts and the metrics and proposes an
action with the reasoning. Application Auto Scaling scales on the p99 alarm
([ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)) and sees only what
crossed a threshold. [ADR-0015](../../../adrs/0015-ops-agent.md) chose a
separate ops agent that looks at the metrics on a schedule, can be asked by the
user, and never changes the cluster itself.

## What Changes

- A Lambda function (`AgentFunction`) runs on a schedule (EventBridge
  Scheduler) and when the user writes a text message to the Telegram bot. One
  run builds a snapshot: the metrics with timestamps, the alarm states, the
  shards (desired and running), the limits of the executor (minimum, maximum,
  cooldown, last add), and the current time. It calls Bedrock once. The model answers
  with a verdict (a forced tool call): status, summary, reasoning with the
  metric values, and an action (`none`, `add_shard` or `remove_shard`). There is no tool loop.
- Every run sends a message to the Telegram chat: time, status, summary and
  reasoning. A run with status `ok` is sent without a notification. The chat is
  the history of the agent. Nothing is stored in AWS. The full prompt and the
  answer go to CloudWatch Logs.
- If the action is `add_shard` or `remove_shard`, the message has an Approve
  button. The button holds the action and the time when it stops being valid.
  When the user presses it, the webhook function checks the time and invokes the
  executor asynchronously. The executor writes the result to the chat. A
  proposal that is not approved is ignored.
- The executor is one Lambda function in the VPC, in `scaling.py`, where
  `add-autoscaling` writes `PATCH`. It reads the running shards, checks the
  maximum, the minimum and the cooldown, adds a shard, or removes the highest
  one after the coordinator moved its keys. `PATCH` calls it and only adds.
  The webhook calls it with an action. It is the only code that changes the
  number of shards.
- A Telegram bot is the channel of the user. A webhook function behind its own
  API Gateway HTTP API accepts a request only with the secret header of
  Telegram and a `chat_id` from the allowlist. A text message goes to
  `AgentFunction` asynchronously. When it is a reply to a message of the
  agent, the text of that message goes into the prompt too.
- The bot has a menu with the buttons Shards, Metrics and Scaling actions. A
  button only reads and runs the code that builds the snapshot.
- A new template `iac/ops-agent.yaml`: the schedule, the two Lambda functions,
  the HTTP API of the webhook, the SSM parameters, and the IAM roles of the
  agent (read-only plus Bedrock) and of the webhook (can invoke the executor,
  no right to change shards, no Bedrock).

Out of scope: `rebalance`, a scale-in policy of Application Auto Scaling (only
an approved `remove_shard` removes a shard), the algorithm that moves the keys
([ADR-0018](../../../adrs/0018-rebalancing.md)), a defence against text in the messages
of the user beyond the executor checks.

## Capabilities

### New Capabilities

- `ops-agent`: what starts a run, what the model sees and answers, what is sent
  to the chat, how a proposal is approved, and what the executor checks before
  it changes a shard.

### Modified Capabilities

None.

## Impact

- Infrastructure: new `iac/ops-agent.yaml`, `iac/root.yaml`. The IAM role of
  the agent has Bedrock invoke, CloudWatch read, ECS describe and read of the
  token of the bot, and no right to change a service. The role of the webhook
  has `lambda:InvokeFunction` on the executor and no Bedrock and no right to
  change a service. The executor, in the VPC, has `ecs:UpdateService` and reads
  the token of the bot to write the result to the chat. A public
  webhook URL and SecureString parameters in SSM Parameter Store are new. The
  metrics and the reasoning go to Telegram.
- Code: the snapshot, the call of the model, the report to the chat, the
  button, and the check of an action in the executor.
- Depends on `add-autoscaling` (the executor and the shard services, its stack
  in `root.yaml`), `add-rebalancing` (`/leave-shard` of the coordinator) and
  `add-dashboard-alerts` (the metrics and the alarms the agent reads). It
  changes the code of `PATCH` from `add-autoscaling`, so `add-autoscaling` is
  implemented first.
- Menu: the webhook function reads ECS, CloudWatch and Application Auto Scaling.
- Cost: one model call per run, also when everything is fine, and one Telegram
  message per run.
