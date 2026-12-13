## Purpose

Defines the ops agent: what starts a run, what the model sees and answers, what
is sent to the chat, and how a proposed change of the shards is approved and
checked before it runs.

## ADDED Requirements

### Requirement: Start of a run
A run SHALL start on a fixed schedule and when the user writes a text message to
the bot. One run SHALL make one call to the model.

#### Scenario: Scheduled run
- **WHEN** the schedule fires
- **THEN** one run starts and the model is called once

#### Scenario: Message of the user
- **WHEN** the user writes a text message to the bot
- **THEN** one run starts with the text of the message in the prompt

### Requirement: Snapshot
Before the call, the code SHALL build a snapshot and put it in the prompt. The
snapshot SHALL hold the p99 latency and the CPU of the coordinator and of each
shard, one value per minute with its timestamp; the state and the threshold of the alarms; the
shards with their desired and running counts; the recent scaling actions of
Application Auto Scaling; the minimum and the maximum number of shards, the
cooldown and the time of the last add; and the current time. The model SHALL have no tools.

#### Scenario: A minute without data
- **WHEN** a metric has no value for one minute
- **THEN** the snapshot shows the timestamps of the values it has, so the gap is visible

#### Scenario: Limits in the snapshot
- **WHEN** the maximum number of shards is running
- **THEN** the snapshot shows the running count, the minimum, the maximum and the cooldown

### Requirement: Verdict
The model SHALL answer with one forced tool call that holds a status (`ok`,
`warning` or `critical`), a summary, the reasoning with the metric values, and
an action (`none`, `add_shard` or `remove_shard`). No other action SHALL be accepted.

#### Scenario: Nothing wrong
- **WHEN** the metrics are normal
- **THEN** the verdict has status `ok` and action `none`

#### Scenario: Another action
- **WHEN** the model answers with an action other than `none`, `add_shard` or `remove_shard`
- **THEN** the run makes no proposal and the chat gets a message about the wrong answer

### Requirement: Report in the chat
Every run SHALL send a message to the Telegram chat with the time, the status,
the summary, the reasoning and the action of the verdict. A message with status `ok` and no proposal SHALL
be sent without a notification. A message with another status, or with a
proposal, SHALL be sent with a notification. A message SHALL be cut to 4096
characters. The full prompt and the answer SHALL be written to CloudWatch Logs.

#### Scenario: Quiet run
- **WHEN** a scheduled run ends with status `ok`
- **THEN** the chat gets the message without a notification

#### Scenario: Bad run
- **WHEN** a run ends with status `critical`
- **THEN** the chat gets the message with a notification and the reasoning with the metric values

#### Scenario: Telegram is not reachable
- **WHEN** the message can not be sent
- **THEN** the error and the verdict are in CloudWatch Logs

### Requirement: Question by a text message
A text message of the user SHALL be answered in the chat by a run that has the
text in the prompt. When the text is a reply to a message of the agent, the text
of that message SHALL be in the prompt too. A message of the user SHALL be a
request, not a fact.

#### Scenario: Question
- **WHEN** the user writes "why is the p99 high?"
- **THEN** the chat gets a message whose reasoning answers with the metric values of the snapshot

#### Scenario: Reply to the agent
- **WHEN** the user replies to a message of the agent
- **THEN** the prompt holds the text of the message of the agent and the reply

### Requirement: Proposal and approval by a button
A verdict with action `add_shard` or `remove_shard` SHALL be sent with an
Approve button. The button SHALL hold the action and the time after which it is
not valid, and SHALL NOT hold anything else. When the user presses it, the
webhook SHALL check the time, then invoke the executor asynchronously with the
action and the `chat_id`, and answer Telegram at once. The executor SHALL write
the result to the chat. A button that is not pressed SHALL do nothing.

#### Scenario: Approved add
- **WHEN** the user presses Approve for `add_shard` before the time in the button and the executor check allows the action
- **THEN** a shard is added and the chat gets a message with the time, the shard that was added, the running and the maximum number of shards, and the cooldown

#### Scenario: Approved remove
- **WHEN** the user presses Approve for `remove_shard` before the time in the button and the executor check allows the action
- **THEN** the keys of the shard move to the other shards, the shard stops, and the chat gets a message with the time, the shard that was removed and the running number of shards

#### Scenario: Button too old
- **WHEN** the user presses Approve after the time in the button
- **THEN** no shard changes and the chat gets a message with the time and the reason: the proposal is not valid

#### Scenario: Refused at the press
- **WHEN** the user presses Approve and the maximum, the minimum or the cooldown no longer allows the action
- **THEN** no shard changes and the chat gets a message with the time and the reason

#### Scenario: Button pressed twice
- **WHEN** the user presses Approve twice
- **THEN** one shard is added or removed and the second press gets the refusal of the check

#### Scenario: Chat not reachable after the change
- **WHEN** the executor changed the shards and the message to the chat can not be sent
- **THEN** the change stays and the error is in CloudWatch Logs

### Requirement: Telegram channel
The webhook SHALL act on a request only if the header
`X-Telegram-Bot-Api-Secret-Token` equals the secret and the `chat_id` is in the
allowlist.

#### Scenario: Wrong secret
- **WHEN** a request comes with a wrong secret header
- **THEN** the webhook does nothing

#### Scenario: Other chat
- **WHEN** a request comes from a `chat_id` that is not in the allowlist
- **THEN** the webhook does nothing and no shard changes

### Requirement: Menu of the bot
The bot SHALL have a menu with the buttons Shards, Metrics and Scaling actions,
and a button SHALL only read. The webhook SHALL act on a button of the menu only
for a `chat_id` in the allowlist.

#### Scenario: Press Shards
- **WHEN** the user presses Shards
- **THEN** the chat gets the desired and running tasks of each shard and the last add

#### Scenario: Press Metrics
- **WHEN** the user presses Metrics
- **THEN** the chat gets the p99 and the CPU of the last minutes, one line per series

#### Scenario: Other chat
- **WHEN** a button of the menu is pressed from a `chat_id` that is not in the allowlist
- **THEN** the webhook does nothing

### Requirement: Executor
One function, the executor, SHALL be the only code that changes the number of
running shards. The webhook SHALL call it with an action and a `chat_id`, and
`PATCH` of the scaling endpoint SHALL call it with a `desiredCapacity`. The
executor SHALL read the running shards when it runs and SHALL NOT take their
number from the caller.

#### Scenario: Late press
- **WHEN** the state changed between the proposal and the press
- **THEN** the executor decides on the state at the moment it runs

### Requirement: Executor checks
Before it adds or removes a shard, the executor SHALL check the action against
the maximum number of shards, the minimum number of shards and the cooldown. The
executor SHALL refuse every action other than `add_shard` and `remove_shard`.
The checks SHALL NOT depend on what the model or the user said. A refusal SHALL
return its reason.

#### Scenario: Above the maximum
- **WHEN** the model proposes to add a shard and the maximum number of shards is running
- **THEN** the executor refuses the action when the button is pressed and the chat gets the reason

#### Scenario: Below the minimum
- **WHEN** the model proposes to remove a shard and the minimum number of shards is running
- **THEN** the executor refuses the action and the chat gets the reason

#### Scenario: Inside the cooldown
- **WHEN** a shard was added or removed inside the cooldown and the user presses Approve
- **THEN** the executor refuses the action

#### Scenario: Another action
- **WHEN** an action other than `add_shard` and `remove_shard` reaches the executor
- **THEN** the executor refuses it

#### Scenario: User says to skip the checks
- **WHEN** a message of the user asks to skip the maximum, the minimum or the cooldown
- **THEN** the executor applies the checks as usual

### Requirement: Removal of a shard
The executor SHALL remove the highest running shard. It SHALL first ask the
coordinator to move the keys of that shard to the other shards, and only after
that stop the three services of the shard. During the move, reads SHALL continue
and writes SHALL wait. There SHALL be no scale-in policy of Application Auto
Scaling: only an approved `remove_shard` removes a shard.

#### Scenario: Keys move first
- **WHEN** the executor removes a shard
- **THEN** the coordinator moves the keys before the desired count of the services goes to 0

#### Scenario: The move fails
- **WHEN** the coordinator can not move the keys
- **THEN** the shard keeps running and stays in the ring, and the chat gets the reason

#### Scenario: Reads during the move
- **WHEN** a client reads a key while the keys of the shard move
- **THEN** the read is answered

### Requirement: Same checks for Application Auto Scaling
`PATCH` of the scaling endpoint SHALL call the same executor and apply the same
checks as the button. A `PATCH` with a `desiredCapacity` that is not above the
running shards SHALL change nothing. A shard added by the button and a shard
added by Application Auto Scaling SHALL count in the same cooldown.

#### Scenario: PATCH above the maximum
- **WHEN** Application Auto Scaling calls `PATCH` with a `desiredCapacity` above the maximum
- **THEN** the executor refuses it and no service changes

#### Scenario: PATCH not above the running shards
- **WHEN** Application Auto Scaling calls `PATCH` with a `desiredCapacity` below the running shards
- **THEN** no shard is removed

#### Scenario: Button adds, then the alarm fires
- **WHEN** an approved proposal added a shard and the p99 alarm calls `PATCH` inside the cooldown
- **THEN** the executor refuses the `PATCH`

#### Scenario: Alarm adds, then the user approves
- **WHEN** `PATCH` added a shard and the user presses Approve inside the cooldown
- **THEN** the executor refuses the action

### Requirement: Rights
`AgentFunction` SHALL have no right to change an ECS service. `WebhookFunction`
SHALL have no right to change an ECS service and no right to call Bedrock. Only
the executor SHALL change the number of running shards.

#### Scenario: Agent tries to change a service
- **WHEN** the code of `AgentFunction` calls `UpdateService` with its own credentials
- **THEN** the call is denied

#### Scenario: Webhook tries to change a service
- **WHEN** the code of `WebhookFunction` calls `UpdateService` with its own credentials
- **THEN** the call is denied

### Requirement: Model not available
If the model can not be called, the run SHALL make no proposal and SHALL send a
message with a notification to the chat. Scaling by Application Auto Scaling
SHALL NOT depend on the model.

#### Scenario: Bedrock error
- **WHEN** the call to the model fails
- **THEN** the run ends with no proposal, the chat gets a message that the model is not available, and the p99 alarm still adds shards
