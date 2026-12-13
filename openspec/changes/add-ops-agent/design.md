## Context

See proposal.md - Why. [ADR-0015](../../../adrs/0015-ops-agent.md) fixes the
model (Bedrock), the shape (a snapshot built by code and one model call), what
starts a run, the chat as the history, the approval by a button, and what the
model may do. The executor is the function in `scaling.py` that `add-autoscaling`
builds for `PATCH`
([ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)).

## Goals / Non-Goals

**Goals:** one run end to end: schedule or user message, snapshot, one model
call, report in the chat, button, executor check, add a shard. The snapshot and
the verdict can be tested on a laptop with a fake model and fake clients.

**Non-Goals:** `rebalance`, a scale-in policy of Application Auto Scaling, a
memory of the model between runs.

## Decisions

The choices and their alternatives are in ADR-0015. Below is only what the code
and the templates need on top of it.

- `iac/ops-agent.yaml` holds the schedule, the two Lambda functions, the HTTP
  API of the webhook, and the IAM roles. The interval of the schedule, the
  Bedrock model ID, the cooldown, the maximum, and the time that a button stays
  valid are template parameters. Their values are set when the task that
  deploys them is done.
- `AgentFunction` runs one run: it builds the snapshot, calls the model, sends
  the report to the chat, and writes the prompt and the answer to CloudWatch
  Logs. The schedule sends `{}` and the webhook sends `{"message": text,
  "reply_to": text or null}`. The model client has a read timeout shorter than
  the timeout of the function, so a slow model gives the message "model not
  available" and not a timeout of the function.
- The snapshot is built from the code of `get_metrics` and `get_shard_state`.
  `get_metrics` returns the timestamps with the values. The alarm states come
  from `DescribeAlarms` of CloudWatch. The limits (minimum, maximum, cooldown) are the
  environment variables of the executor, so the prompt and the executor use
  the same numbers.
- The verdict is the answer of Bedrock Converse with `toolChoice` set to one
  tool, `report`. Its schema has the status, the summary, the reasoning, and an
  action with the enum `none`, `add_shard` and `remove_shard`. The system prompt says that a
  message of the user is a request, not a fact, and that the proposal must name
  the metric values.
- The report: first line `HH:MM UTC · status`, then the summary, the reasoning
  and a last line with the action (`Proposal: add_shard` or `Action: none`),
  cut to 4096 characters. Status `ok` without a proposal is sent
  with `disable_notification`. A proposal gets the Approve button.
- The button: `callback_data` is `a:<action>:<unix time>`, where the time is
  the send time plus the parameter. The limit of `callback_data` is 64 bytes.
  There is no Reject button: a proposal that nobody presses does nothing.
- The executor is one Lambda function in the VPC (`scaling.py`). It has
  `ecs:UpdateService` and `ecs:DescribeServices` on the shard services, the
  token of the bot, and a way to the coordinator. `PATCH` calls it with
  `desiredCapacity` and adds a shard only when that number is above the running
  shards. The webhook calls it with `{"action", "chat_id"}`. It reads the
  running shards itself, checks the maximum, the minimum and the cooldown, and
  does the action. `WebhookFunction` has no `ecs:UpdateService` and no Bedrock,
  only `lambda:InvokeFunction` on the executor.
- On Approve the webhook checks the time and invokes the executor with
  `InvocationType` `Event`, then returns 200. A removal moves keys and can
  take longer than the timeout of the webhook, so the executor writes the result
  to the chat (`HH:MM UTC`, then one line, for example `Shard 3 added. 3 of 3
  shards run. Cooldown 300 s.`). A press after the time, and a refusal, write
  the reason the same way. The `PATCH` path has no `chat_id` and writes
  nothing.
- Removal: the executor takes the highest running shard, calls `/leave-shard` on
  the coordinator (the mirror of `/join-shard`, defined by [ADR-0018](../../../adrs/0018-rebalancing.md)),
  and only after it succeeds sets the desired count of the three services to 0.
  Reads continue during the move and writes wait. If the call fails, nothing is
  stopped and the reason goes to the chat.
- A text message: the webhook calls `AgentFunction` with `InvokeType` `Event`
  and returns 200 to Telegram at once. A reply to a message of the agent
  (`reply_to_message`) adds the text of that message as `reply_to`.
- The webhook has its own HTTP API in `ops-agent.yaml`, not a route of
  `gateway.yaml`, because that gateway checks a Cognito JWT on every route and
  Telegram can not send one. The route is `POST /telegram`. The function
  accepts a request only if the header `X-Telegram-Bot-Api-Secret-Token` equals
  the secret given to `setWebhook` and the `chat_id` is in the allowlist
  (a template parameter). It always returns 200, so Telegram does not repeat a
  request that we ignore.
- The token of the bot and the secret of the webhook header are SecureString
  parameters of SSM Parameter Store. The functions read them when they run, so
  they are not in a variable of the function. The functions are outside the VPC
  and reach Telegram directly. `AgentFunction` reads the token of the bot; the
  model has no tools, so it can not read it.
- The menu: the command `/menu` sends the buttons Shards, Metrics and Scaling
  actions. `callback_data` is `m:shards`, `m:metrics` or `m:actions`, and it
  passes the same `chat_id` check as the other buttons. A button runs the code
  of the snapshot in the webhook function, so its role has read access to ECS,
  CloudWatch and Application Auto Scaling. Metrics is one line per series, so a
  message stays under 4096 characters.

## Risks / Trade-offs

- [The model gives a wrong reasoning, and nothing in the code checks it] → the
  user reads the reasoning before pressing Approve, and the executor checks the
  action at the press.
- [The model sees only the snapshot: a metric that is not in it is invisible,
  and a change slower than the window of the snapshot (60 minutes) is not
  seen] → accepted in ADR-0015. A new metric is a change of the snapshot code.
- [The model does not remember the earlier runs, so it can propose the same
  action every run] → the snapshot holds the limits and the last add, so the
  model has the reason to answer `none` at the maximum or inside the cooldown.
  The executor refuses anyway.
- [The agent proposes a shard that Application Auto Scaling just added] → the
  snapshot holds the recent scaling actions and the last add, and the cooldown
  of the executor refuses the second add.
- [A run costs tokens when everything is fine, and sends a message] → the
  message is silent. The real cost per run is measured in the verify task.
- [The model may not be enabled in the region of the stack] → not checked in
  ADR-0015. The first task checks it before anything else is built.
- [A refused `PATCH` changes what Application Auto Scaling sees] → how AWS
  reacts to an error or to `Failed` is already measured in task 4.2 of
  `add-autoscaling`. Task 3.2 here checks that a refusal inside the cooldown
  does not leave the scalable target stuck.
- [The executor needs the maximum and the last scaling time] → the maximum is
  the number of the scalable target in `add-autoscaling` (3). The last scaling
  time comes from the ECS service events of the shard services, because both
  Application Auto Scaling and the button change a shard through ECS
  (`UpdateService`), so one source sees both. The events are text, and ECS
  keeps only the latest ones of a service, so task 3.4 checks that the time of
  the last add is found and what happens when the event is gone.
- [Two calls pass the check at the same time] → with a minimum of 2 and a
  maximum of 3 every pair ends in a valid state. Two adds target the same shard
  and the second changes nothing. Two removals target the same highest shard,
  and the coordinator moves its keys once. An add and a remove can not both pass:
  at 2 running the remove is refused, at 3 the add is refused.
- [A removal is slower than a timeout] → the webhook does not wait for it. The
  executor has its own timeout, and the result comes to the chat.
- [The webhook URL is public, and it can add a shard] → the secret header and
  the allowlist of `chat_id` are checked first, and the executor checks the
  action again at the press.
- [The token of the bot leaks] → whoever has it can write as the bot, but a
  press of Approve still needs the secret header and an allowlisted `chat_id`.
- [Telegram repeats a webhook, or a user presses an old button] → the time in
  the button limits its age, and a second add is refused by the cooldown.
- [A proposal is approved long after the metrics were read] → the time in the
  button limits the age, and the executor repeats the check at the press. It
  does not check whether the load is still high.
- [The chat is the only history] → the prompt and the answer of every run are
  also in CloudWatch Logs.
