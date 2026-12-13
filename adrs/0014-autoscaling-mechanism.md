# ADR-0014: Autoscaling mechanism

- **Milestone:** M5 — Preparing for production

## Glossary

- **Executor:** the Lambda function that adds or removes a shard
  ([ADR-0015](0015-ops-agent.md)). It checks the maximum, the minimum and the
  cooldown.
- **Application Auto Scaling:** the AWS service that watches an alarm and
  changes the capacity of a resource by a policy. Not used, see the options.
- **Scalable target:** a resource that Application Auto Scaling can scale. For
  our own resource it calls an HTTPS endpoint that we write.
- **SigV4 (Signature Version 4):** the way AWS signs a request with IAM
  credentials.
- **SNS (Simple Notification Service):** the AWS service that takes a message
  and delivers it to everyone subscribed to a topic, for example to a Lambda
  function. An alarm uses it to say that it fired.
- **Lambda function:** our code that AWS runs on demand, with no server to
  manage.

## Context

M5 asks for scaling that adds a shard when the p99 latency is above the
threshold, and removes one when it stays below for N minutes. A shard is
three stateful replicas with their own names and roles, so a copy of a task
is not a new shard. The shards are written by hand in `iac/app.yaml`, so we
must decide what makes the scaling decision and how a new shard is started.

## Decision

**What decides: two CloudWatch alarms.** `capstone-coordinator-p99-latency`
(p99 of the coordinator above 500 ms for 3 minutes in a row,
[ADR-0013](0013-slo.md)) adds a shard. `capstone-coordinator-p99-quiet` (p99
below 200 ms for 30 minutes in a row) removes one. Both send a message to the
SNS topic `capstone-alarms`, and the executor subscribes to it.

**What changes the shards: the executor.** It is the one function that holds
`ecs:UpdateService` for the shards. It checks the maximum (3), the minimum (2)
and the cooldown, whatever started it: an alarm or the button of the ops agent
([ADR-0015](0015-ops-agent.md)). The agent is a second, separate path: it
proposes an action, and the user approves it.

**Missing data.** The quiet alarm treats a minute without data as not
breaching. A minute without requests has no p99, and "no data" is not "low".
It also ends the quiet time. With `breaching`, a crashed coordinator, which
sends nothing, would remove a shard. The cost: an idle cluster keeps its
shards until requests with a low p99 arrive.

## How it works

1. The p99 of the coordinator stays above the threshold. The alarm goes from
   OK to ALARM and sends a message to the SNS topic.
2. SNS invokes the executor. It reads the alarm name and the new state.
   The state ALARM of the p99 alarm means `add_shard`. The state OK, and any
   other alarm of the topic, are ignored.
3. The executor takes the next shard that has no running tasks and sets the
   desired count of its three ECS services from 0 to 1 (`UpdateService`).
4. ECS starts the three tasks of the shard: `shard-N-a` (the leader),
   `shard-N-b` and `shard-N-c` (the followers).
5. The new leader reports its followers to the coordinator and asks to join
   the ring, as it does today. The coordinator moves the keys.
6. The executor writes the result to the chat of the ops agent.

The quiet alarm follows the same path with `remove_shard`.

```mermaid
sequenceDiagram
    participant A as p99 alarm
    participant S as SNS topic
    participant X as Executor
    participant E as ECS
    participant L as New leader
    participant C as Coordinator
    participant U as Chat

    A->>S: state ALARM
    S->>X: invoke with the alarm message
    X->>X: check: maximum, minimum, cooldown
    X->>E: UpdateService, desired count 0 to 1 (three services)
    X->>U: result in the chat
    E-->>L: start shard-N-a, -b, -c
    L->>C: report followers, join the ring
    C->>C: move the keys
```

What changes in the code:

- All shards up to the maximum are written in the IaC. `iac/app.yaml` takes
  their numbers from a parameter, for example `ShardIds: 1,2,3,4`, and a loop
  (`Fn::ForEach`) makes the replica stacks from `iac/replica.yaml`. The
  length of the list is the maximum number of shards.
- `iac/replica.yaml` gets a parameter for the desired count of its service.
  The shards up to the minimum get 1, the others get 0, so they exist but run
  no tasks.
- Scaling changes the number of shards, not the number of replicas of a
  shard: each shard keeps one leader and two followers
  ([ADR-0008](0008-replica-synchronisation.md)).

A shard that stops serves no keys, so for `remove_shard` the executor first
asks the coordinator to move the keys of the highest running shard, and only
then sets the desired count of its three services to 0. During the migration
reads continue and writes wait. The algorithm is decided in
[ADR-0018](0018-rebalancing.md).

## How a shard is started: options

1. **Change `ShardIds` of the live stack with `UpdateStack`.** The code adds
   a number and CloudFormation creates the replica stacks. The stack in AWS
   then differs from the template in git. A deploy with the default list
   would delete the stacks of the added shard. The creation takes minutes,
   and it runs at the peak of the load.
2. **A separate stack for each shard.** The executor calls `CreateStack`. A
   deploy of the root stack cannot delete these stacks, but
   `delete-stack capstone` does not remove them either, so a cleanup script
   is needed to recreate the system from IaC.
3. **Create the ECS services with the ECS API.** The services are outside the
   IaC. Neither a deploy nor `delete-stack` knows them.
4. **All shards up to the maximum are in the IaC with desired count 0, and
   scaling sets the count to 1.** Chosen. The start takes seconds, the IaC
   describes every shard, and nothing is deleted.

## The deploy resets the added shards

A deploy updates every ECS service, because the image digest changes. When
`DesiredCount` is in the template, CloudFormation sets it again on each
update. The shards above the minimum have 0 there, so a deploy stops the
shards that scaling added.

Decision: accept it. A deploy during a high load is rare. If the p99 is still
high, the alarm is still in ALARM and does not fire again, so the agent proposes
the shard at its next run.

Other options:

- **Omit `DesiredCount` from the template.** CloudFormation then keeps the
  existing count on updates. But a service created without it starts with 1
  task, so all shards up to the maximum run from the start and there is
  nothing to scale.
- **The deploy passes the current counts as a parameter.** The count lives in
  two places again, the live services and the parameter.

## Known drawbacks

- **The coordinator is the limit.** In the benchmark the coordinator was at
  100% CPU and the shards at 4–7% ([Benchmark](../docs/Benchmark.md)), so a
  new shard may not lower the p99. The p99 covers the whole path, the
  coordinator included. The snapshot of the agent has the CPU of the
  coordinator and of each shard, so the model can see this and answer
  `none`. Task 5.1 of the change checks whether the p99 falls after the shard
  joins.
- **Joining blocks writes.** `/join-shard` closes the write gate of the
  coordinator while it migrates the keys, so write requests wait and reads
  continue ([ADR-0018](0018-rebalancing.md)). A shard is added when the p99
  is already high, so the p99 grows for the time of the migration. The damage
  is bounded by the maximum number of shards.
- **An alarm action runs once.** It runs when the alarm goes from OK to
  ALARM, and does not repeat while the alarm stays in ALARM. After a refusal
  (cooldown) or an add that did not help, the second shard is added only
  after the alarm goes back to OK and into ALARM again, or when the agent
  proposes it and the user approves.
- **A quiet alarm needs requests.** Because of `notBreaching`, the 30 minutes
  must all have requests with a low p99. A gap resets them.

## Considered options for the mechanism

1. The p99 alarms, SNS, and the executor (chosen). The ops agent proposes and
   the user approves as a separate path to the same executor.
2. The ops agent proposes, the user approves, the executor acts (only path).
3. Application Auto Scaling with a custom resource.

### The p99 alarms, SNS, and the executor (chosen)

The alarms send messages to the existing SNS topic. The executor subscribes to
it, maps the alarm name to `add_shard` or `remove_shard`, and runs the same
check as for a button.

**Pros**
- A scale up and a scale down do not depend on a language model, on Telegram
  or on a press, so a spike is answered when Bedrock is down. The metric is
  p99, not CPU.
- One path changes the shards: the executor checks the maximum, the minimum
  and the cooldown in one place, for the alarm and for the button.
- A repeated SNS message is refused by the cooldown, and the asynchronous
  invoke has no retries, so one alarm adds at most one shard.
- Nothing new to run: the topic, the alarms and the executor exist already.

**Cons**
- An alarm action runs once, at the change to ALARM (see Known drawbacks).
- The executor adds a shard also when the coordinator is the limit, and the
  join blocks writes for nothing. The agent can answer `none` in that case,
  but it does not stop the alarm.
- A removal by an alarm has no human to look at it. The minimum, the cooldown
  and the 30 quiet minutes are the only guards.
- The executor has a second input format next to the button.

### The ops agent proposes, the user approves, the executor acts (only path)

Every run the agent reads the metrics and may propose `add_shard` or
`remove_shard`. It stays as a second path next to the alarms.

**Pros**
- The user sees the reasoning and the metrics before a shard starts. A join
  blocks writes ([ADR-0018](0018-rebalancing.md)), so a shard at a wrong moment
  costs a pause of writes.
- The agent can answer `none` when the coordinator is the limit.

**Cons**
- A spike is answered only after the next run (5 minutes by default) and a
  press. A model outage or an unattended chat stops the scale up. This is why
  it is not the only path: M5 requires an automatic policy.

### Application Auto Scaling with a custom resource

We would register the number of shards as a scalable target in the namespace
`custom-resource`. The resource ID is the URL of an API Gateway REST API that
we write, with `GET` (`desiredCapacity`, `actualCapacity`, `scalingStatus`) and
`PATCH` (`desiredCapacity`) on `/scalableTargetDimensions/{id}`. Calls are
signed with SigV4. AWS provides a step scaling policy, a minimum and a
maximum, a cooldown, and a history of scaling actions. It was built and
removed.

**Pros**
- The policy, the minimum and the maximum, and the history come from AWS.
- A scale up does not depend on a language model.

**Cons**
- The executor still checks the maximum, the minimum and the cooldown for the
  button, so AWS keeps a second minimum, maximum and cooldown of its own.
- It can only add. A removal needs a second path to the shards.
- It needs a REST API with SigV4, a Lambda function for `GET` and a
  service-linked role. The first deploy failed on the missing right
  `iam:CreateServiceLinkedRole`, and the rollback took 30 minutes.
- The contract comes from the sample repository
  `aws-auto-scaling-custom-resource`, not from the AWS user guide. It does not
  say how often AWS calls `GET`, what it does while the status is `InProgress`,
  the timeout of a call, or whether it limits `desiredCapacity`. These were
  never measured.
- The history of AWS does not list the changes of the agent.

## Open points

Numbers and checks that this ADR does not have yet:

- **Minimum and maximum** number of shards, **cooldown**, and the **N
  minutes** and the p99 level of the quiet alarm (`QuietMinutes`,
  `QuietP99Ms` of `root.yaml`; the agent uses the same values).
- **Deploy resets the count.** The documentation says that CloudFormation
  sets `DesiredCount` from the template on each update of a service. Check
  it on a stack with a scaled-out shard: after a deploy, its tasks stop and
  the shard leaves the ring.
- **Cooldown state of the executor.** The executor decides from the ECS
  service events of the shard services, so it keeps no state of its own. Not
  checked: ECS keeps only the latest events of a service, so a cooldown longer
  than that can miss the last change, and the text of the events must be
  checked on the deployed stack.
