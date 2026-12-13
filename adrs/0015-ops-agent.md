# ADR-0015: Ops agent

- **Milestone:** M5 — Preparing for production

## Glossary

- **Ops agent:** a language model that reads the metrics of the store and
  answers with a verdict: what it sees, why, and whether to add or remove a
  shard.
- **Snapshot:** the data that our code collects before it calls the model:
  metrics with timestamps, alarm states, shards, limits, and the current time.
  The model sees only this.
- **Bedrock:** the AWS service that runs language models. A call is signed
  with IAM, and the price is per token.
- **Forced tool call:** a Bedrock option that makes the model answer by calling
  one given tool. The answer is JSON with a fixed shape.
- **Executor:** the scaling Lambda function behind `PATCH` (`scaling.py`), in
  the VPC. It reads the number of running shards itself, checks the maximum, the
  minimum and the cooldown, and adds or removes one shard. It is the only code
  that changes the number of running shards.
- **EventBridge Scheduler:** the AWS service that starts something on a fixed
  schedule.
- **SNS (Simple Notification Service):** the AWS service that takes a message
  and delivers it to everyone subscribed to a topic. A CloudWatch alarm uses
  it to say that it fired.
- **Lambda function:** our code that AWS runs on demand, with no server to
  manage.
- **CloudWatch Logs:** the AWS service that keeps the log lines of a Lambda
  function.
- **Step Functions:** the AWS service that runs a workflow of steps. It can
  pause a step until someone returns a task token.

## Context

M5 asks for an agent that reads the alerts and the metrics and proposes an
action (rebalance, scale up, scale down) with the reasoning. The scaling
itself is decided by Application Auto Scaling
([ADR-0014](0014-autoscaling-mechanism.md)), and the ops agent is a separate
process with its own rights ([ADR-0010](0010-agent-boundaries.md)). We must
decide what the agent is, what starts it, where its history lives, and what it
may do.

## Decision

- **Model:** Bedrock.
- **Shape:** one model call per run. Our code builds the snapshot, and the model
  answers with a forced tool call `report`: a status (`ok`, `warning`,
  `critical`), a summary, the reasoning with the metric values, and an action
  (`none`, `add_shard` or `remove_shard`). The model has no tools.
- **What starts it:** EventBridge Scheduler on a fixed interval, and a text
  message of the user to the Telegram bot.
- **Where it runs:** `AgentFunction` (Lambda) runs a run. It can read and call
  Bedrock, and it has no `ecs:UpdateService`. `WebhookFunction` receives the
  requests of Telegram. It calls `AgentFunction` for a text message, and it
  invokes the executor when the user presses a button. It has no
  `ecs:UpdateService` and no Bedrock.
- **History:** the Telegram chat. Every run sends a message: time, status,
  summary, reasoning. A message with status `ok` and no proposal is sent without
  a notification. Nothing is stored in AWS. The full prompt and the answer go to
  CloudWatch Logs.
- **What it may do:** the model can only return a verdict. If the action is
  `add_shard` or `remove_shard`, the message has an Approve button. The button
  holds the action and the time after which it is not valid. When the user
  presses it, `WebhookFunction` checks the time and invokes the executor
  asynchronously with the action and the `chat_id`, and answers Telegram at
  once. The executor writes the result to the chat when it is done, because a
  removal moves keys and can take longer than the timeout of the webhook. A proposal that nobody
  approves does nothing. The prompt allows `remove_shard` only when the p99
  stays low for N minutes and more than the minimum number of shards run. N and
  the p99 level are template parameters.
- **Telegram:** the bot is the channel. The webhook is a Lambda function behind
  its own API Gateway HTTP API. It acts on a request only if it has the secret
  header of Telegram and a `chat_id` from the allowlist. The token of the bot is
  in SSM Parameter Store (SecureString), which costs nothing and has no rotation
  we need.
- **Menu:** the bot has buttons Shards, Metrics and Scaling actions. A button
  only reads. It runs the code that builds the snapshot, with the rights of the
  webhook function, and acts only for a `chat_id` in the allowlist.
- **Messages of the user:** a message is a request, not a fact. The model must
  support its answer with metric values, and the executor checks the action
  whatever the model or the user said. When the message is a reply to a message
  of the agent, the text of that message goes into the prompt, so the model sees
  what the user answers.
- **Executor:** one function. Application Auto Scaling calls it through API
  Gateway (`PATCH`, SigV4) as in [ADR-0014](0014-autoscaling-mechanism.md), and
  `WebhookFunction` invokes it directly with `lambda:InvokeFunction`. Both
  callers share the maximum, the minimum (2) and the cooldown. The webhook sends
  an action, not a number: the executor reads the running shards at the moment
  it runs, so a late or repeated press is checked against the current state.
  `PATCH` only adds: a `desiredCapacity` that is not above the running shards
  changes nothing, so Application Auto Scaling can never remove a shard. It
  returns the reason of a refusal, for example `cooldown`, next to
  `desiredCapacity`; Application Auto Scaling reads only `desiredCapacity`.
  When the call has a `chat_id`, the executor writes the result to the chat, so
  its role reads the token of the bot and the function reaches Telegram.
- **Removal:** the executor takes the highest running shard. It asks the
  coordinator to move the keys of that shard to the new owners (`/leave-shard`,
  the mirror of `/join-shard`), and only then sets the desired count of its
  three services to 0. During the migration reads continue and writes wait. The
  algorithm is decided in [ADR-0018](0018-rebalancing.md). There is no scale-in policy of
  Application Auto Scaling and no second alarm: only the agent removes a shard.
- **Why the executor is in the VPC:** the migration needs the coordinator, and
  `WebhookFunction` is outside the VPC because it must reach Telegram. A direct
  path from the webhook to the coordinator was rejected: it is a second entry
  that only a security group protects, and the gateway logs do not show it.
- **If the model is not available:** no proposal is made, and the chat gets a
  message with a notification. Scale up by Application Auto Scaling does not
  depend on the model and continues.

## Who changes shards

```mermaid
flowchart LR
    alarm[p99 alarm] --> aas[Application Auto Scaling]
    aas -->|PATCH| exec
    agent[Agent proposal] -->|Approve button| web[WebhookFunction]
    web -->|invoke| exec
    exec["Executor<br/>maximum, minimum, cooldown"] -->|remove only: move the keys| coord[Coordinator]
    exec -->|UpdateService| ecs[ECS services of the shard]
```

## One run

```mermaid
sequenceDiagram
    participant S as Schedule or user
    participant A as AgentFunction
    participant M as Bedrock
    participant T as Telegram chat
    participant W as WebhookFunction
    participant X as Executor
    participant C as Coordinator
    participant E as ECS

    S->>A: start (or text message through the webhook)
    A->>A: build the snapshot
    A->>M: one call, forced tool report
    M-->>A: status, summary, reasoning, action
    A->>T: message (silent if ok), Approve button if add_shard or remove_shard
    T->>W: user presses Approve
    W->>W: check the time of the button
    W->>X: invoke asynchronously: action, chat_id
    X->>X: check maximum, minimum, cooldown
    X->>C: remove only: move the keys of the shard
    X->>E: UpdateService
    X->>T: result or reason of a refusal
```

## What the user sees and writes

```mermaid
flowchart TD
    run["Run: schedule or text message"] --> snap[Snapshot]
    snap --> model[One model call]
    model --> verdict{Verdict}
    verdict -->|"status ok"| quiet["Message without a notification"]
    verdict -->|"warning or critical"| loud["Message with a notification"]
    verdict -->|"action add_shard or remove_shard"| button["Message with a notification<br/>and an Approve button"]
    quiet --> read[User reads it, or writes back]
    loud --> read
    button --> tap{User}
    tap -->|taps Approve| exec["Webhook: button time<br/>Executor: maximum, minimum,<br/>cooldown"]
    tap -->|ignores| none[Nothing happens]
    exec --> result[Result in the chat]
    read -->|text or reply| run
```

What the user can do:

| The user | What happens |
|---|---|
| Does nothing | A message with status `ok` stays in the chat as history |
| Taps Approve | The webhook checks the time of the button, the executor checks the maximum, the minimum and the cooldown and adds or removes the shard, and the chat gets the result or the reason of a refusal |
| Ignores the button | Nothing happens, and the button stops being valid |
| Writes a text message | A run starts with the text in the prompt, and the chat gets the answer |
| Replies to a message of the agent | The same, and the text of that message is in the prompt too. The agent does not read the chat, so the reply is the only way to say what the user answers |

An example of the chat (the numbers are made up):

```text
14:05 UTC · ok                      (no notification)
Everything is normal. p99 of the coordinator is 140 ms (threshold 500).
2 of 3 shards run. Nothing to do.

14:15 UTC · warning                 (notification)
p99 rose from 140 ms to 430 ms in 10 minutes. The coordinator CPU is 74%,
the shards are at 5 to 8%. The cooldown is over and shard 3 is free.
Proposal: add_shard. Caution: the coordinator is close to its limit, so a
third shard may not lower the p99.                      [ Approve ]

14:16 UTC
Shard 3 added. 3 of 3 shards run. Cooldown 300 s.

user: Why is the coordinator CPU so high?
14:22 UTC · warning
The coordinator CPU was 38% at 14:00 and 74% at 14:15, while the shards
stayed under 8%. All requests go through the coordinator, so more shards do
not lower its CPU. Action: none.
```

## Consequences

- The proposal is as good as the model. A wrong reasoning is possible, and
  nothing in the code checks it. This is why a human presses the button, and why
  the executor checks the action itself at the press.
- The model has no tools, so it sees only the snapshot. A metric that is not in
  the snapshot is invisible, and a change slower than the window of the snapshot
  (60 minutes) is not seen. A new metric is a change of the snapshot code.
- The model does not remember earlier runs. It can propose the same action in
  every run while the p99 is high. The snapshot holds the maximum, the minimum,
  the cooldown and the last add, so the model has the reason to answer `none`, and the
  executor refuses anyway.
- The model reads text from the user. The snapshot holds numbers and the text of
  the scaling actions of AWS, not log lines. The model can not act, so a text
  that fools it can only make a wrong proposal that the user reads.
- Every run costs tokens and sends a message, also when everything is fine. The
  number of model calls is the same in every run, so the cost per day is the
  number of runs times the cost of one call. Messages with status `ok` are
  silent.
- The chat is the only history. If the chat is deleted, the history is gone. The
  prompt and the answer of every run stay in CloudWatch Logs.
- The user must read the reasoning before the press. The approval covers the
  one action on the button, `add_shard` or `remove_shard`, and nothing else.
- Two callers reach the executor: Application Auto Scaling and the button. They
  can pass the check at the same time. `add_shard` sets the desired count of the
  next shard to 1, so a second add of the same shard changes nothing. With a
  maximum of 3 and a minimum of 2 only one shard can be added. With a larger
  maximum two shards could be added inside the cooldown.
- A button is valid until the time in it. The executor checks the maximum and the
  cooldown at the press, but not whether the load is still high.
- Removing a shard deletes its data, so its keys move first
  ([ADR-0014](0014-autoscaling-mechanism.md)). During the migration reads
  continue and writes wait. The model can not propose `rebalance`.
- The metrics and the reasoning go to Telegram, outside AWS. Telegram bots have
  no end-to-end encryption. This is accepted, because the data are the metrics
  of the shards.
- The webhook URL is public, and it can add or remove a shard. The secret
  header and the allowlist of `chat_id` stop other callers, and the executor
  checks the action again whoever pressed. Whoever has the token of the bot can write as the bot,
  but can not press Approve without these two.
- Not set yet: N minutes and the p99 level after which the agent may propose
  `remove_shard` (template parameters), and the run interval, the cooldown and
  the time of a button.
- Not checked: that the model we need is enabled in the region of the stack.
- The stack of the ops agent depends on the autoscaling stack, because the
  webhook invokes the executor of that stack. The autoscaling stack is not in
  `iac/root.yaml` yet.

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

1. One model call on a snapshot that our code builds.
2. An agent loop with tools that the model calls to read the data.

**Option 1: One model call on a snapshot** (chosen)

- Pros:
  - A run has one model call, so its time and cost are the same every run, and
    the time fits in one Lambda timeout.
  - The model always sees the metrics and the limits, because the code puts
    them in. It can not skip a metric or an alarm.
  - A test is a snapshot in and a verdict out, with a fake model.
  - There is no loop that can reach a cap, and no tool call that can fail in
    the middle of a run.
- Cons:
  - The model can not ask for a metric that is not in the snapshot, for example
    the CPU of the coordinator when the p99 is high, unless the snapshot holds
    it. The snapshot holds the CPU of every service.
  - The snapshot is built in every run, also when nothing is wrong.

**Option 2: An agent loop with tools**

- Pros:
  - The model decides what to look at. A quiet run can stop after one metrics
    call, and a bad run can compare the coordinator and the shards.
  - It scales to a large number of metrics that do not fit in a prompt.
- Cons:
  - The number of model calls per run is not fixed, so the cost and the time
    vary, and the loop needs a cap and a timeout that covers the cap.
  - The model can skip a metric, and the run is harder to predict, so a trace
    is needed to see why the model chose an action.
  - We have a few metrics (p99, CPU, alarms, shards), so the tools would only
    read what fits in the prompt.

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
  - It sees a trend that has not crossed a threshold yet, so it can propose
    before the alarm.
  - The user can start a run at any time.
- Cons:
  - The model is called on every run, also when everything is fine. Every
    5 minutes is 288 runs a day, and each costs tokens.

### Where the history lives

1. The Telegram chat, and CloudWatch Logs for the full prompt and answer.
2. A JSON file in S3.
3. A DynamoDB table.

**Option 1: The Telegram chat** (chosen)

- Pros:
  - The user reads the history where the agent writes, with no tool to open a
    file.
  - There is no state in AWS, so there is nothing to lose in a race of two
    writers and nothing that can stay locked after a failed run.
- Cons:
  - The model does not read the history back, so it does not remember earlier
    runs.
  - If the chat is deleted, the history is gone. CloudWatch Logs keeps the
    prompt and the answer of each run.

**Option 2: A JSON file in S3**

- Pros:
  - The model can read the history, so it can remember earlier runs.
  - It can be read and edited with `aws s3 cp`.
- Cons:
  - S3 has no append. A write is read, change, write, so two writers can lose
    an entry.
  - The user still needs the chat to see the history, so it is stored twice.

**Option 3: A DynamoDB table**

- Pros:
  - A write of one item is atomic, and a conditional write can stop two runs
    from writing the same entry.
  - The model can read the history.
- Cons:
  - A table, an IAM policy and a reader in the code, for a history that the user
    already reads in the chat.

### How a proposal is approved

1. The workflow waits for a task token (Step Functions).
2. A button that runs the executor when it is pressed.

**Option 1: The workflow waits for a task token**

- Pros:
  - Step Functions keeps a record of each step and closes the wait at a
    timeout.
  - The approval is part of one execution.
- Cons:
  - The state of the wait lives in two places, the execution and the entry that
    holds the token. If the execution fails for another reason than the timeout,
    the entry stays waiting, and every later run sees a wait and does nothing.
  - The token is too long for a button, so a stored entry maps the button to the
    token, and two writers of that entry can lose it.
  - The executor can refuse after the user approved, and the user does not
    see it unless the workflow tells them.

**Option 2: A button that runs the executor** (chosen)

- Pros:
  - There is no state between the proposal and the press, so nothing can stay
    waiting after a failure. If the webhook fails, the button does nothing and
    can be pressed again.
  - The check of the maximum and the cooldown runs at the press, so it sees the
    state of that moment. The user sees the result in the chat at once.
  - The time in the button limits the age of an approval.
- Cons:
  - There is no record of the decision except the chat and the logs.
  - The proposal is not linked to the execution of the run that made it. A
    button holds only the action and the time.

### How the user talks to the agent

1. The AWS CLI.
2. A chat client in the terminal.
3. A web page behind the gateway of [ADR-0016](0016-user-access.md).
4. A Telegram bot.

**Option 1: The AWS CLI**

- Pros:
  - Nothing new to build.
- Cons:
  - The agent has no way to send its reasoning to the user, and the user must
    run a command to start a run and to approve.

**Option 2: A chat client in the terminal**

- Pros:
  - It shows the reasoning and sends the approval with the AWS rights of the
    user.
- Cons:
  - It works only on the machine that has the AWS keys.

**Option 3: A web page behind the gateway**

- Pros:
  - It uses the Cognito login that already exists.
- Cons:
  - We must build and keep a page, and a function with the right to add a
    shard.

**Option 4: A Telegram bot** (chosen)

- Pros:
  - It works from a phone, and the agent writes the history and the proposal to
    the chat with a button.
  - Telegram keeps the message, so the proposal is not lost.
- Cons:
  - The data leave AWS.
  - A public webhook and a token of the bot must be protected.
  - The callback of a button holds at most 64 bytes, so it carries only the
    action and the time.

### Who changes shards

1. The webhook function and the `PATCH` function each change ECS.
2. One executor function in the VPC that both call.
3. The webhook function in the VPC.

**Option 1: The webhook and the `PATCH` function each change ECS**

- Pros:
  - The stack of the ops agent does not depend on the autoscaling stack.
  - The webhook gets the reason of a refusal from `scaling.check` in its own
    process, with no contract with another function.
- Cons:
  - Two roles hold `ecs:UpdateService`: two writers.
  - The maximum, the minimum and the cooldown are checked in two processes.
  - The webhook is outside the VPC, so it can not ask the coordinator to move
    the keys, and it can not remove a shard.

**Option 2: One executor function in the VPC that both call** (chosen)

- Pros:
  - One role holds `ecs:UpdateService` for the shards. The webhook has no
    right to change a service.
  - The maximum, the minimum and the cooldown are checked in one place.
  - The executor is in the VPC, so it reaches the coordinator to move the keys
    before it stops a shard.
- Cons:
  - The stack of the ops agent depends on the autoscaling stack, which is not
    in `iac/root.yaml` yet.
  - The executor must return the reason of a refusal next to
    `desiredCapacity`, and the webhook needs `lambda:InvokeFunction` on it.

**Option 3: The webhook function in the VPC**

- Pros:
  - The webhook can call the coordinator itself, so it can remove a shard.
  - The stack of the ops agent does not depend on the autoscaling stack.
- Cons:
  - Both functions still hold `ecs:UpdateService`, and the limits are checked in
    two processes.
  - The webhook needs a route from the VPC to Telegram.
  - The webhook becomes a second entry to the coordinator, protected only by a
    security group and not in the gateway logs.

### What the model may do

1. Propose only.
2. Propose, and the executor runs it after the user presses a button.
3. The model calls the tool that changes shards itself, after the user
   confirms.

**Option 1: Propose only**

- Pros:
  - The model has no right to act.
- Cons:
  - The human makes the change by hand.

**Option 2: Propose, and the executor runs it after the press** (chosen)

- Pros:
  - The model has no right to act, so text in the request can not start an
    action.
  - The function that runs the executor has no Bedrock, so the model has no
    path to `ecs:UpdateService`.
  - The executor checks the action (maximum, minimum, cooldown) at the press and
    changes exactly one shard.
  - The same executor serves Application Auto Scaling.
- Cons:
  - The executor and the button are ours to build.

**Option 3: The model calls the tool after confirmation**

- Pros:
  - The model fills in the call itself, and the human sees the exact call.
- Cons:
  - Text in the request can reach a tool call, and only the human stops it.
  - The call has the rights of whoever confirms, which is more than changing
    one service needs.
