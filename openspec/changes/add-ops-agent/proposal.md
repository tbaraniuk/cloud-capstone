## Why

M5 asks for an agent that reads the alerts and the metrics and proposes an
action with the reasoning. Application Auto Scaling scales on the p99 alarm
([ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)) and sees only what
crossed a threshold. [ADR-0015](../../../adrs/0015-ops-agent.md) chose a
separate ops agent that looks at the metrics on a schedule, can be asked by the
user, and never changes the cluster itself.

## What Changes

- A Step Functions Standard state machine runs one tick. EventBridge Scheduler
  starts it on a fixed interval, and a message of the user starts the same
  state machine.
- A Lambda function reads the history file (`history.json` in S3) and runs the
  agent loop on Bedrock with the tools `get_metrics`, `get_shard_state`,
  `read_history`, `ask_user`, `propose_action` and `finish`. The loop has a
  cap on the number of steps. Every model message and tool call is written to a
  trace in S3.
- After `propose_action` the executor checks the action, and the state machine
  waits for a task token. After `ask_user` it waits for a task token too. The
  user returns the token through a Telegram bot: buttons for a proposal
  (`decision`), a reply for a question (`answer`). The AWS CLI stays as a
  fallback. A wait has a timeout. At the timeout the execution closes and
  the history file marks the entry `expired`. The executor runs only the exact
  approved action.
- The executor is the Lambda function behind the `PATCH` endpoint of
  `add-autoscaling`. This change adds the check of an action (minimum, maximum,
  cooldown, refusal of `remove_shard` and `rebalance`) and makes `PATCH` call
  it, so Application Auto Scaling and the agent share it. The executor gets a
  second entry for the agent.
- A Telegram bot is the channel of the user. A webhook Lambda function behind
  its own API Gateway HTTP API accepts a request only with the secret header of
  Telegram and a `chat_id` from the allowlist. The Lambda function that saves a
  waiting entry sends it to the chat. A button holds the id of the entry, not
  the task token. A text message starts a tick, and only a reply to the
  question is an answer. The command `/trace` returns the trace.
- A new template `iac/ops-agent.yaml`: the state machine, the schedule, the
  Lambda functions, the HTTP API of the webhook, the right to read the token of
  the bot, the S3 bucket for the history and the traces, and the IAM roles of
  the agent (read-only) and of the executor.

Out of scope: `remove_shard` and `rebalance` (the executor refuses them until
the rebalancing algorithm exists), a defence against text in the messages of
the user beyond the executor checks.

## Capabilities

### New Capabilities

- `ops-agent`: what starts a tick, what the agent loop may do, the history
  file, the approval of a proposal, and what the executor checks before it
  changes a shard.

### Modified Capabilities

None.

## Impact

- Infrastructure: new `iac/ops-agent.yaml`, `iac/root.yaml`. The IAM role of
  the agent has Bedrock invoke, CloudWatch read, ECS describe and S3 access to
  its own bucket, and no right to change a service. A public webhook URL and a
  SecureString parameter in SSM Parameter Store are new. The metrics and the reasoning go to
  Telegram.
- Code: the agent loop with its tools, the history file code, the executor
  entry for the agent.
- Depends on `add-autoscaling` (the executor and the shard services) and
  `add-dashboard-alerts` (the metrics and the alarms the agent reads). It
  changes the code of `PATCH` from `add-autoscaling`, so `add-autoscaling` is
  implemented first.
- Cost: every tick costs Bedrock tokens, also when everything is fine. While a
  proposal or a question waits, there is no model call.
