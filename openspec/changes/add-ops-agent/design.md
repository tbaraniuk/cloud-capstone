## Context

See proposal.md - Why. [ADR-0015](../../../adrs/0015-ops-agent.md) fixes the
model (Bedrock), the shape (an agent loop with tools in one Lambda function
inside a Step Functions Standard state), what starts a tick, the history file,
the approval with a task token, and what the model may do. The executor is the
Lambda function that `add-autoscaling` builds for `PATCH`
([ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)).

## Goals / Non-Goals

**Goals:** one tick end to end: schedule or user message, history check, agent
loop, executor check, approval, executor run. The loop can be run on a laptop
with fake tools.

**Non-Goals:** `remove_shard` and `rebalance` (the executor refuses them), a
lock for the history file.

## Decisions

The choices and their alternatives are in ADR-0015. Below is only what the code
and the templates need on top of it.

- `iac/ops-agent.yaml` holds the state machine, the EventBridge Scheduler
  schedule, the S3 bucket (`history.json` and the traces), and the Lambda
  functions. The interval of the schedule, the cap on the steps of the loop,
  the Bedrock model ID, the cooldown of the executor and the timeout of the
  wait for a task token (one for a proposal and for a question) are template
  parameters. Their values are set when the task that deploys them is done.
- The state machine has these states: read the history, a choice on
  "proposal or question waits" (if yes, the message of the user, if any, is
  added and the execution ends), the agent loop, a choice on the result. After
  `propose_action` it has the executor check, then a state that saves the
  proposal with the task token and waits (`waitForTaskToken`). After `ask_user`
  it has the same kind of state for the question. After the wait a state
  records the decision, then the executor runs an approved action, or the
  agent loop continues with the answer. `finish`, a refusal, a reject and a
  timeout end the execution. A `Catch` on the wait states catches the timeout
  and marks the entry `expired`.
- The agent loop is plain Python with a list of tools. The tools are passed to
  the loop, so a test passes fake tools and a fake model. The history code
  reads and writes either S3 or a local file with the same interface.
- The agent has its own IAM role: Bedrock invoke, CloudWatch read, ECS describe,
  S3 read and write on its bucket. It has no `ecs:UpdateService`. The executor
  has its own role with `ecs:UpdateService` on the shard services only.
- The executor gets two entries: the one behind `PATCH` (from `add-autoscaling`)
  and one for the agent that takes an action. This change writes the check
  function and changes `PATCH` to call it. Both entries call it, so they share
  the minimum, the maximum and the cooldown. `add-autoscaling` is implemented
  first, and its `PATCH` is changed here. The entry for the
  agent is called twice for one proposal: once to check before the wait, once
  to run after the approval, with the check repeated. The action is stored with
  the task token, so the second call runs the action that was checked.
- `remove_shard` and `rebalance` return a refusal from the check. Nothing else
  in the executor changes when the rebalancing algorithm comes.
- The task token is returned with `send-task-success`. The output is
  `{"decision": "approve"}` or `{"decision": "reject"}` for a proposal, and
  `{"answer": "..."}` for a question. A reject is not `send-task-failure`, so a
  failure of the wait means a real error or the timeout. A message of the user
  is a `start-execution` with the message as input. The first state of the
  tick appends it to the history file, also when something waits.
- The channel is a Telegram bot. The webhook has its own HTTP API in
  `ops-agent.yaml`, not a route of `gateway.yaml`, because that gateway checks
  a Cognito JWT on every route and Telegram can not send one. The route is
  `POST /telegram`.
  - The webhook Lambda function accepts a request only if the header
    `X-Telegram-Bot-Api-Secret-Token` equals the secret given to `setWebhook`
    and the `chat_id` is in the allowlist (a template parameter). Otherwise it
    does nothing.
  - The Lambda function that saves a waiting entry sends it to the chat with
    the buttons Approve and Reject. A failure of Telegram goes to the log, the
    entry is still saved, and the CLI still works.
  - `callback_data` is the id of the entry, because it is limited to 64 bytes
    and a task token is longer. The webhook reads the token from the history
    file and compares the id with the entry that waits now, so a button of an
    old entry does nothing.
  - An answer to a question is a reply (`reply_to_message`) to the message of
    the question. A text message that is not such a reply is a message of the
    user and goes to `start-execution`.
  - A second `send-task-success` for the same token fails. The webhook treats
    that error as done, because Telegram repeats a webhook that was slow.
  - A message to the chat is cut to 4096 characters. `/trace` returns the trace
    of the last run, which the tick writes to `trace.json` in the bucket.
  - The token of the bot is in SSM Parameter Store (SecureString). The template
    gives the function the right to read it, and the function reads it when it
    runs, so the token is not in a variable of the function. The secret of the webhook
    header is a second SecureString parameter. The Lambda functions that talk
    to Telegram are outside the VPC and reach it directly.
- The menu: the command `/menu` sends the buttons Shards, Metrics, Scaling
  actions and Tables. `callback_data` is `m:shards`, `m:metrics`, `m:actions`
  or `m:tables`, and it passes the same `chat_id` check as the other buttons.
  - Shards, Metrics and Scaling actions run the code of `get_shard_state` and
    `get_metrics` in the webhook Lambda function, so its role gets the same
    read-only rights as the role of the agent and no `ecs:UpdateService`.
  - Tables calls `POST /list-tables` on the gateway of `add-remote-access`,
    not the coordinator. The coordinator has one checked entry (the gateway)
    for every reader, and a second direct path from the Lambda function would
    be protected only by a security group and would not show in the logs of
    the gateway.
  - The bot has its own Cognito app client with `client_credentials`. The
    function gets a token from the token endpoint of the Cognito domain with
    the client id and the secret, keeps it in a variable of the module until it
    expires (one hour), and sends it as `Authorization: Bearer`. The secret of
    the client is a SecureString in SSM Parameter Store, read when the function
    runs, as the token of the bot.
  - A resource server in `auth.yaml` defines the scope of the bot. The gateway
    accepts the new client in the audience. `/list-tables` accepts the scope of
    the bot and `openid`, and every other route accepts only `openid`, so the
    token of the bot can not reach `/create` or `/delete`.
  - If Cognito or the gateway fails, the function sends a short message to the
    chat and nothing else changes.

## Risks / Trade-offs

- [The history file has no append, so a message of the user that arrives during
  a tick can overwrite an entry] → accepted in ADR-0015. A waiting proposal or
  question stops scheduled ticks, so only a message of the user can collide.
- [The model gives a wrong reasoning, and nothing in the code checks it] → the
  user approves, and the executor checks the action itself.
- [The agent proposes a shard that Application Auto Scaling just added] →
  `get_shard_state` returns the recent scaling actions, and the cooldown of the
  executor refuses the second add.
- [A tick costs tokens when everything is fine] → the cap on the steps, and no
  model call while a proposal or a question waits. The real cost per tick is
  measured in the verify task.
- [The model may not be enabled in the region of the stack] → not checked in
  ADR-0015. The first task checks it before anything else is built.
- [A refused `PATCH` changes what Application Auto Scaling sees] → how AWS
  reacts to an error or to `Failed` is already measured in task 4.2 of
  `add-autoscaling`. Task 3.2 here checks that a refusal inside the cooldown
  does not leave the scalable target stuck.
- [The executor needs the minimum, the maximum and the last scaling time] →
  the minimum and the maximum are the numbers of the scalable target in
  `add-autoscaling` (2 and 3). The last scaling time comes from the ECS service
  events of the shard services, because both Application Auto Scaling and the
  agent change a shard through ECS (`UpdateService`), so one source sees both.
  The events are text, and ECS keeps only the latest ones of a service, so task
  3.4 checks that the time of the last add is found and what happens when the
  event is gone.
- [The webhook URL is public, and it can approve a change of the shards] →
  the secret header and the allowlist of `chat_id` are checked first, and the
  executor checks the action again whoever approved it.
- [The token of the bot leaks] → whoever has it can write as the bot, but an
  approval still needs the secret header and an allowlisted `chat_id`.
- [The secret of the bot client leaks] → whoever has it gets a token that only
  `/list-tables` accepts, because the other routes need `openid`. Task 6.5
  checks it.
- [Telegram repeats a webhook, or a user presses an old button] → the id of the
  entry is compared with the waiting entry, and a repeated token is not an
  error.
- [A proposal or a question that nobody answers blocks the ticks] → the timeout
  closes the execution and marks the entry `expired`. Task 5.7 checks it.
- [A proposal is approved long after the metrics were read] → the executor
  repeats the check before the run, and the timeout limits the age.
