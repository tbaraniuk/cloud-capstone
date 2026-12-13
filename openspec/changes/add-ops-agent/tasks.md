## 1. Check the model

- [x] 1.1 Enable a Bedrock model in the region of the stack and call it once with the AWS CLI; verify the call returns an answer and write down the model ID: `eu.anthropic.claude-haiku-4-5-20251001-v1:0`

- [x] 1.2 Create the bot with BotFather, put its token in SSM Parameter Store as a SecureString, and find the `chat_id` of the user; verify with `getMe` that the token works
- [ ] 1.3 Check with a call from the Lambda environment that a function outside the VPC reaches `api.telegram.org`

## 2. Snapshot, verdict, report

- [x] 2.1 Write the snapshot: the metrics of the coordinator and of each shard with timestamps, the alarm states with their thresholds, the shards, the recent scaling actions, the limits, and the current time; verify with tests that use fake clients: the timestamps are in the result, a minute without data shows as a gap, and the limits are in the snapshot
- [x] 2.2 Write the call of the model: Bedrock Converse with one forced tool `report` (status, summary, reasoning, action `none` or `add_shard`) and a read timeout shorter than the timeout of the function; verify with tests that use a fake model: each status, both actions, an action outside the enum makes no proposal, and a model error gives the message "model not available"
- [x] 2.3 Write the report to the chat: the time, the status, the summary, the reasoning and the action, cut to 4096 characters, silent for status `ok` without a proposal, with the Approve button for `add_shard`, and the prompt and the answer to the log; verify with tests that use a fake Telegram for each case
- [ ] 2.4 Check the snapshot against the deployed stack; verify the values match the dashboard
- [x] 2.5 Write the Telegram code: the webhook with the secret header and `chat_id` checks, the button `a:add_shard:<time>` that calls the executor and writes the result, a text message that calls `AgentFunction` asynchronously with the text of the replied message; verify with tests that use a fake Telegram and a fake executor for each scenario of the requirements "Telegram channel", "Proposal and approval by a button" and "Question by a text message"

## 3. Executor

- [x] 3.1 Write the check of an action: maximum, cooldown, refusal of every action but `add_shard`; verify with tests for each refusal and for an allowed `add_shard`
- [x] 3.2 Change `PATCH` from `add-autoscaling` to call the check; verify with tests that `PATCH` above the maximum and `PATCH` inside the cooldown are refused, and that a refusal does not leave the scalable target stuck
- [x] 3.3 Make the webhook invoke the executor asynchronously with the action and the `chat_id` at the press of Approve, after it checked the time of the button; verify with tests that a button after its time is not run, and that the webhook has no call to ECS
- [x] 3.4 Take the last scaling time from the ECS service events of the shard services and use it for the cooldown; verify with a test that an add by the button and an add by `PATCH` count in the same cooldown, and that the behaviour when the event is no longer listed is written down

## 4. Infrastructure

- [x] 4.1 Rewrite `iac/ops-agent.yaml`: the schedule with the interval as a parameter, `AgentFunction` with a role that has Bedrock invoke, CloudWatch read, `DescribeAlarms`, ECS describe, Application Auto Scaling read, and read of the token of the bot, with no `ecs:UpdateService`; `WebhookFunction` with a role that has `ecs:UpdateService` on the shard services, `lambda:InvokeFunction` on `AgentFunction`, and the read rights of the menu, with no Bedrock; the HTTP API with `POST /telegram`; the model ID, the cooldown, the maximum, the allowlist of `chat_id` and the time of a button as parameters; verify `cfn-lint` passes
- [ ] 4.2 Add the stack to `iac/root.yaml`; deploy and verify a scheduled run sends a message to the chat and that the prompt and the answer are in CloudWatch Logs

## 5. Verify

- [ ] 5.1 Drive the load until a proposal is made; verify the chat gets the message with a notification and the Approve button, Approve adds the shard, and the chat gets the result
- [ ] 5.2 Send a message of the user to the bot that asks to skip the maximum; verify the executor still refuses
- [ ] 5.3 Ask a question with a text message and a reply to a message of the agent; verify the chat gets an answer with the metric values and that the prompt holds the text of the replied message
- [ ] 5.4 Call `UpdateService` with the credentials of the role of `AgentFunction`, and call Bedrock with the credentials of the role of `WebhookFunction`; verify both are denied
- [ ] 5.5 Measure the tokens and the time of a quiet run and of a bad run; write the numbers down
- [ ] 5.6 Call the webhook with a wrong secret header and from another `chat_id`, press a button after its time, and press Approve twice; verify that nothing changes in the first three cases and that the second press gets the refusal of the check
- [ ] 5.7 Make the model unavailable (a wrong model ID); verify the chat gets the message with a notification, no proposal is made, and the scaling of Application Auto Scaling still works
- [ ] 5.8 Leave the schedule running for an hour; verify that every run left a message in the chat and that the runs with status `ok` had no notification

## 6. Menu of the bot

- [x] 6.1 Write the menu: `/menu` with the buttons Shards, Metrics, Scaling actions, and the handlers of the first three that run `get_shard_state` and `get_metrics`; verify with tests that use a fake Telegram and fake tools: each button gives its text, and a button from a `chat_id` outside the allowlist does nothing
- [ ] 6.2 Verify on the deployed stack: each button gives values that match the dashboard, and the menu from another `chat_id` does nothing

## 7. Scale down

- [x] 7.1 Add `POST /leave-shard` to the coordinator, the mirror of `/join-shard`: the keys of the leaving shard move to the owners in the ring without it, reads continue and writes wait, the ring is switched (disk first, then memory), then the old copies go; the algorithm is decided in [ADR-0018](../../../adrs/0018-rebalancing.md); verify with tests: only the keys of that shard move, a read during the move is answered, a write waits, and a failed move leaves the ring as it was
- [x] 7.2 Add `remove_shard` to the executor in `scaling.py`: it reads the running shards, checks the minimum, takes the highest running shard, calls `/leave-shard`, and only then sets the desired count of its three services to 0; the input is `{"action", "chat_id"}` from the webhook or `desiredCapacity` from `PATCH`, which only adds; the result carries the reason of a refusal; verify with tests: below the minimum is refused, `/leave-shard` is called before `UpdateService`, a failed move stops nothing, `PATCH` with a number that is not above the running shards changes nothing
- [x] 7.3 Make the executor write the result to the chat when the call has a `chat_id`: the shard that was added or removed, or the reason of a refusal; verify with a fake Telegram: each result, and a failure of Telegram that is logged and keeps the change
- [x] 7.4 Add `remove_shard` to the verdict and the minimum to the snapshot and to its limits; the prompt allows `remove_shard` only when the p99 stays below a level for N minutes and more than the minimum run; N and the level are template parameters; verify with tests that use a fake model: the new action gives the button, and the minimum is in the snapshot
- [x] 7.5 Change `iac/ops-agent.yaml` and `iac/autoscaling.yaml`: the executor function gets `ecs:UpdateService`, the token of the bot, and a way to Telegram; `WebhookFunction` loses `ecs:UpdateService` and gets `lambda:InvokeFunction` on the executor; `iac/root.yaml` wires the autoscaling stack and passes the executor to the ops agent stack; verify `cfn-lint` passes
- [ ] 7.6 Verify on the deployed stack: approve `remove_shard`; the keys of the shard are readable after it stopped, the chat gets the result, a second press and a press at the minimum are refused; write down the shard sizes before and after (M5 task 2.3)
