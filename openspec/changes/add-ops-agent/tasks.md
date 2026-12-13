## 1. Check the model

- [x] 1.1 Enable a Bedrock model in the region of the stack and call it once with the AWS CLI; verify the call returns an answer and write down the model ID: `eu.anthropic.claude-haiku-4-5-20251001-v1:0`

- [x] 1.2 Create the bot with BotFather, put its token in SSM Parameter Store as a SecureString, and find the `chat_id` of the user; verify with `getMe` that the token works
- [ ] 1.3 Check with a call from the Lambda environment that a function outside the VPC reaches `api.telegram.org`

## 2. History and agent loop

- [x] 2.1 Write the history file code (messages, proposals, questions, decisions, and the waiting entry with its task token) for S3 and for a local file; verify with a test that a history written by hand is read back and that a write changes only the intended entry
- [x] 2.2 Write the agent loop with the tools `get_metrics`, `get_shard_state`, `read_history`, `ask_user`, `propose_action`, `finish` and a cap on the steps; verify with tests that use a fake model and fake tools: each of the three ends, and the cap ends a run with no proposal
- [x] 2.3 Write the trace (every model message and tool call); verify with a test that a run with two tool calls writes both with their results
- [x] 2.4 Write the tick entry: read the history first, end with no model call if a proposal or a question waits, and add the message of the user to the history file in that case; verify with tests for both cases, for a message while something waits, and for the model error (no proposal, error in the trace)
- [ ] 2.5 Write the real `get_metrics` (CloudWatch) and `get_shard_state` (ECS and Application Auto Scaling history); verify against the deployed stack that the values match the dashboard

- [x] 2.6 Write the Telegram code: the message with the buttons for a waiting entry (cut to 4096 characters), the webhook with the secret header and `chat_id` checks, a button, a reply to a question, text that is not a reply, `/trace`, and a repeated token treated as done; verify with tests that use a fake Telegram for each scenario of the requirements "Telegram channel" and "Buttons and answers"

## 3. Executor

- [x] 3.1 Write the check of an action: minimum, maximum, cooldown, refusal of `remove_shard` and `rebalance`; verify with tests for each refusal and for an allowed `add_shard`
- [x] 3.2 Change `PATCH` from `add-autoscaling` to call the check; verify with tests that `PATCH` above the maximum and `PATCH` inside the cooldown are refused, and that a refusal does not leave the scalable target stuck
- [x] 3.3 Add the executor entry for the agent: check, then run the exact action with `UpdateService`; verify with a test that a different action than the checked one is not run
- [x] 3.4 Take the last scaling time from the ECS service events of the shard services and use it for the cooldown; verify with a test that an add by the agent and an add by `PATCH` count in the same cooldown, and that the behaviour when the event is no longer listed is written down

## 4. Infrastructure

- [x] 4.1 Add `iac/ops-agent.yaml`: the S3 bucket, the Lambda functions, the IAM role of the agent (no `ecs:UpdateService`) and of the executor, the state machine with `waitForTaskToken` for a proposal and for a question (a state saves the entry with the token, a state records the decision, a `Catch` marks `expired`), and the schedule with the interval, the cap, the model ID, the cooldown and the timeout of the wait as parameters; verify `cfn-lint` passes
- [x] 4.2 Add to `iac/ops-agent.yaml` the HTTP API with `POST /telegram`, the webhook Lambda function, the right to read the SecureString parameter with the token of the bot, the SecureString parameters of the token and of the webhook secret, and the allowlist of `chat_id` as a parameter; make the function that saves a waiting entry send it to the chat; verify `cfn-lint` passes
- [ ] 4.3 Add the stack to `iac/root.yaml`; deploy and verify a scheduled tick runs and ends with `finish` or a proposal, and that the trace is in S3

## 5. Verify

- [ ] 5.1 Drive the load until a proposal is made; verify the chat gets the proposal with the buttons, the execution waits, Approve runs the shard add, and Reject changes nothing
- [ ] 5.2 Send a message of the user to the bot that asks to skip the maximum; verify the executor still refuses
- [ ] 5.3 Ask a question with a message that makes the model call `ask_user`; verify the chat gets the question, the execution waits, no scheduled tick calls the model, a text message that is not a reply is added but is not the answer, and a reply to the question continues the loop, which reads both
- [ ] 5.4 Call `UpdateService` with the credentials of the agent role; verify it is denied
- [ ] 5.5 Measure the number of model calls and the tokens of a quiet tick and of a bad tick; write the numbers down
- [ ] 5.6 Call the webhook with a wrong secret header and from another `chat_id`, press a button of an old entry, and press Approve twice; verify that nothing changes in the first three cases and that the second press ends with no error
- [ ] 5.7 Set a short timeout and leave a proposal and a question unanswered; verify the execution closes, the history file marks the entry `expired`, and the next tick calls the model

## 6. Menu of the bot

- [x] 6.1 Write the menu: `/menu` with the buttons Shards, Metrics, Scaling actions and Tables, and the handlers of the first three that run `get_shard_state` and `get_metrics`; verify with tests that use a fake Telegram and fake tools: each button gives its text, and a button from a `chat_id` outside the allowlist does nothing
- [x] 6.2 Write the client of the gateway: the token from the Cognito token endpoint with `client_credentials`, kept until it expires, and the call of `POST /list-tables`; verify with tests that use a fake HTTP: the token is reused, a new one is taken after it expires, and a 401 or an unreachable gateway gives a short message to the chat
- [x] 6.3 Add to `iac/auth.yaml` the resource server with the scope and the app client with a secret and `client_credentials`; change `iac/gateway.yaml`: the new client in the audience, `/list-tables` accepts the scope of the bot and `openid`, every other route only `openid`; verify `cfn-lint` passes
- [x] 6.4 Add to `iac/ops-agent.yaml` the SecureString parameter of the client secret, the right to read it, the read-only rights on ECS, CloudWatch and Application Auto Scaling for the webhook Lambda function (no `ecs:UpdateService`), and the variables with the token URL, the gateway URL and the client id; verify `cfn-lint` passes
- [ ] 6.5 Verify on the deployed stack: each button gives values that match the dashboard, Tables matches `list_tables` of the MCP server, the token of the bot on `/create` is refused by the gateway, and the menu from another `chat_id` does nothing
