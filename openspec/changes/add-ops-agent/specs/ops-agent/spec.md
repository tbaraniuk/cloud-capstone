## Purpose

Defines the ops agent: what starts a run, what the model may read and do, where
it keeps what it saw before, and how a proposed change of the shards is
approved and checked before it runs.

## ADDED Requirements

### Requirement: Start of a tick
A tick SHALL start on a fixed schedule and on a message of the user. Both
SHALL start the same workflow, and one execution SHALL be one tick.

#### Scenario: Scheduled tick
- **WHEN** the schedule fires
- **THEN** one execution of the workflow starts

#### Scenario: Message of the user
- **WHEN** the user sends a message
- **THEN** one execution of the workflow starts and the message is added to the history file

### Requirement: Nothing waiting
A tick SHALL read the history file first. If a proposal or a question waits for
the user, the tick SHALL end without a model call. A message of the user that
starts a tick while a proposal or a question waits SHALL be added to the history
file and SHALL NOT be taken as an answer.

#### Scenario: Proposal waits
- **WHEN** a tick starts and the history file has a proposal that waits
- **THEN** the tick ends and the model is not called

#### Scenario: Question waits
- **WHEN** a tick starts and the history file has a question that waits
- **THEN** the tick ends and the model is not called

#### Scenario: Message while something waits
- **WHEN** the user sends a message and a proposal or a question waits
- **THEN** the message is added to the history file, the tick ends, and the model is not called

### Requirement: Tools of the model
The model SHALL have these tools only: `get_metrics`, `get_shard_state`,
`read_history`, `ask_user`, `propose_action` and `finish`. `get_metrics` SHALL
read CloudWatch for a metric and a time window, for the coordinator or for one
shard. `get_shard_state` SHALL return the shards, their desired and running
counts, and the recent scaling actions of Application Auto Scaling. No tool
SHALL change a service, a shard or a record.

#### Scenario: Metric of one shard
- **WHEN** the model calls `get_metrics` for one shard and a time window
- **THEN** the call returns the values of that metric for that shard in that window

#### Scenario: Recent scaling actions
- **WHEN** Application Auto Scaling added a shard a few minutes ago and the model calls `get_shard_state`
- **THEN** the result lists that scaling action

### Requirement: Ends of a run
A run SHALL end with `propose_action`, `ask_user` or `finish`. The loop SHALL
have a cap on the number of steps. A run that reaches the cap SHALL end with no
proposal.

#### Scenario: Nothing to do
- **WHEN** the model calls `finish` with a note
- **THEN** the run ends and the note is saved in the history file

#### Scenario: Cap reached
- **WHEN** the model has used the maximum number of steps and has not ended the run
- **THEN** the run ends, no action is proposed, and the trace shows that the cap was reached

### Requirement: Proposal with reasoning
`propose_action` SHALL name one action (add a shard, remove a shard, or
rebalance) and the reasoning with the metric values that support it. The
proposal SHALL be saved in the history file as waiting.

#### Scenario: Proposal saved
- **WHEN** the model calls `propose_action`
- **THEN** the history file holds the action, the reasoning and the metric values, and the proposal is marked as waiting

### Requirement: Question to the user
`ask_user` SHALL save the question in the history file as waiting, and the
workflow SHALL wait for a task token. The user SHALL answer by returning the
token with the answer. The answer SHALL be saved in the history file, and the
workflow SHALL go back to the agent loop, which reads the question and the
answer from the history file.

#### Scenario: Question and answer
- **WHEN** the model calls `ask_user` and the user answers later with the token
- **THEN** nothing calls the model while the user is away, and after the answer the loop runs again and reads both from the history file

#### Scenario: Message instead of an answer
- **WHEN** a question waits and the user sends a message with `start-execution`
- **THEN** the message is added to the history file and the question still waits

### Requirement: Waiting for the user
A proposal and a question SHALL both wait for a task token. The token SHALL be
saved in the waiting entry of the history file. A wait SHALL have a timeout.
When the timeout ends with no answer, the execution SHALL close, the entry
SHALL be marked `expired`, and the next tick SHALL call the model.

#### Scenario: No answer
- **WHEN** a proposal or a question waits and the timeout ends
- **THEN** the execution closes, the entry is marked `expired`, and the next tick calls the model

### Requirement: Approval of a proposal
After the executor accepts a proposal, the workflow SHALL wait for a task token.
The user SHALL approve or reject the proposal by returning the token with
`decision` set to `approve` or `reject`. On reject the workflow SHALL end with
no change. On approve the executor SHALL run the exact action that was proposed
and checked, and no other.

#### Scenario: Approved
- **WHEN** the user approves a proposal to add a shard
- **THEN** the executor runs that action and the history file records the decision

#### Scenario: Rejected
- **WHEN** the user rejects a proposal
- **THEN** no shard changes and the history file records the decision

### Requirement: Telegram channel
The user SHALL talk to the agent through a Telegram bot, and the AWS CLI SHALL
stay as a fallback. The webhook SHALL act on a request only if the header
`X-Telegram-Bot-Api-Secret-Token` equals the secret and the `chat_id` is in the
allowlist. A waiting proposal or question SHALL be sent to the chat. A message
to the chat SHALL be cut to 4096 characters, and the command `/trace` SHALL
return the trace of the last run.

#### Scenario: Wrong secret
- **WHEN** a request comes with a wrong secret header
- **THEN** the webhook does nothing

#### Scenario: Other chat
- **WHEN** a request comes from a `chat_id` that is not in the allowlist
- **THEN** the webhook does nothing and no task token is returned

#### Scenario: Telegram is not reachable
- **WHEN** the message about a waiting entry can not be sent
- **THEN** the entry is still saved as waiting and the AWS CLI can return its token

### Requirement: Buttons and answers
A proposal SHALL be sent with the buttons Approve and Reject. The data of a
button SHALL be the id of the entry and SHALL NOT be the task token. The
webhook SHALL take the token from the history file and SHALL act only if the id
is the id of the entry that waits now. An answer to a question SHALL be a reply
to the message of the question. Other text SHALL be a message of the user.

#### Scenario: Press Approve
- **WHEN** the user presses Approve on the proposal that waits
- **THEN** the token is returned with `decision` set to `approve`

#### Scenario: Old button
- **WHEN** the user presses a button of an entry that is no longer the entry that waits
- **THEN** nothing is returned and no shard changes

#### Scenario: Button pressed twice
- **WHEN** the webhook is called twice for the same button
- **THEN** the second call ends with no error and nothing changes

#### Scenario: Reply to the question
- **WHEN** the user replies to the message of a question
- **THEN** the token is returned with that text as `answer`

#### Scenario: Text that is not a reply
- **WHEN** the user writes text that is not a reply to a question that waits
- **THEN** a tick starts with the text as a message, and the question still waits

### Requirement: Menu of the bot
The bot SHALL have a menu with the buttons Shards, Metrics, Scaling actions and
Tables, and a button SHALL only read. The webhook SHALL act on a button of the
menu only for a `chat_id` in the allowlist. Tables SHALL call `POST
/list-tables` on the gateway with a JWT that the bot gets from Cognito with its
own app client (`client_credentials`). The scope of that client SHALL be
accepted only by `/list-tables`.

#### Scenario: Press Shards
- **WHEN** the user presses Shards
- **THEN** the chat gets the desired and running tasks of each shard and the last scaling actions

#### Scenario: Press Tables
- **WHEN** the user presses Tables
- **THEN** the bot sends the JWT of its client to `/list-tables` and the chat gets the list of tables

#### Scenario: Token of the bot on another route
- **WHEN** the token of the bot is sent to a route other than `/list-tables`
- **THEN** the gateway refuses it

#### Scenario: Gateway is not reachable
- **WHEN** Cognito or the gateway fails after the user presses Tables
- **THEN** the chat gets a short message that the tables are not available and nothing else changes

### Requirement: Executor checks
Before it waits for approval, and again before it runs the action, the executor
SHALL check the action against the minimum and the maximum number of shards and
the cooldown. The executor SHALL refuse `remove_shard` and `rebalance`. The
checks SHALL NOT depend on what the model or the user said.

#### Scenario: Above the maximum
- **WHEN** the model proposes to add a shard and the maximum number of shards is running
- **THEN** the executor refuses the action and the workflow ends without waiting for approval

#### Scenario: Inside the cooldown
- **WHEN** a shard was added by Application Auto Scaling inside the cooldown and the model proposes to add another
- **THEN** the executor refuses the action

#### Scenario: Remove a shard
- **WHEN** the model proposes `remove_shard` or `rebalance`
- **THEN** the executor refuses the action

#### Scenario: User says to skip the checks
- **WHEN** a message of the user asks to skip the minimum, the maximum or the cooldown
- **THEN** the executor applies the checks as usual

### Requirement: Same checks for Application Auto Scaling
`PATCH` of the scaling endpoint SHALL apply the same checks as the agent: the
minimum, the maximum and the cooldown. A shard added by the agent and a shard
added by Application Auto Scaling SHALL count in the same cooldown.

#### Scenario: PATCH above the maximum
- **WHEN** Application Auto Scaling calls `PATCH` with a `desiredCapacity` above the maximum
- **THEN** the executor refuses it and no service changes

#### Scenario: Agent adds, then the alarm fires
- **WHEN** an approved action of the agent added a shard and the p99 alarm calls `PATCH` inside the cooldown
- **THEN** the executor refuses the `PATCH`

#### Scenario: Alarm adds, then the agent proposes
- **WHEN** `PATCH` added a shard and the agent proposes to add another inside the cooldown
- **THEN** the executor refuses the proposal

### Requirement: Rights of the agent
The agent SHALL have no right to change an ECS service. Only the executor SHALL
change the number of running shards.

#### Scenario: Agent tries to change a service
- **WHEN** the code of the agent calls `UpdateService` with its own credentials
- **THEN** the call is denied

### Requirement: Trace
Every model message and every tool call of a run SHALL be written to a trace in
S3.

#### Scenario: Run with two tool calls
- **WHEN** a run makes two tool calls and ends with `finish`
- **THEN** the trace holds the model messages, both tool calls with their results, and the end

### Requirement: Model not available
If the model can not be called, the tick SHALL make no proposal and SHALL write
the error to the trace. Scaling by Application Auto Scaling SHALL NOT depend on
the model.

#### Scenario: Bedrock error
- **WHEN** the call to the model fails
- **THEN** the tick ends with no proposal, the error is in the trace, and the p99 alarm still adds shards
