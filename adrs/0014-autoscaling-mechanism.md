# ADR-0014: Autoscaling mechanism

- **Milestone:** M5 — Preparing for production

## Glossary

- **Application Auto Scaling:** the AWS service that watches an alarm and
  changes the capacity of a resource by a policy.
- **Scalable target:** a resource that Application Auto Scaling can scale.
  It is identified by a resource ID, a scalable dimension, and a namespace.
- **SigV4 (Signature Version 4):** the way AWS signs a request with IAM
  credentials. A caller without a valid signature is rejected.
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

Two questions, two answers.

**What decides: Application Auto Scaling with a custom resource.**
AWS gives the policy, the minimum and the maximum, the cooldown, and the
history of scaling actions. We write only the endpoint that Application Auto
Scaling calls and the code behind it.

**When it decides: the p99 alarm of the coordinator.** A shard is added when
`capstone-coordinator-p99-latency` (threshold 500 ms, from
[ADR-0013](0013-slo.md)) is in ALARM. The scaling policy is the action of this
alarm.

## How it works

1. The p99 alarm goes to ALARM.
2. Application Auto Scaling sends `PATCH` to our endpoint with the new
   `desiredCapacity`.
3. The code behind `PATCH` is the executor of
   [ADR-0015](0015-ops-agent.md). For a `desiredCapacity` above the running
   shards it takes the next shard that has no running tasks and sets the
   desired count of its three ECS services from 0 to 1 (`UpdateService`).
4. ECS starts the three tasks of the shard: `shard-N-a` (the leader),
   `shard-N-b` and `shard-N-c` (the followers).
5. The new leader reports its followers to the coordinator and asks to join
   the ring, as it does today. The coordinator moves the keys.
6. Application Auto Scaling calls `GET`. `desiredCapacity` is the number of
   shards whose services have the desired count 1. `actualCapacity` is the
   number of shards that have joined the ring. While they differ,
   `scalingStatus` is `InProgress`.

```mermaid
sequenceDiagram
    participant A as p99 alarm
    participant AAS as Application Auto Scaling
    participant API as API Gateway
    participant X as Executor
    participant E as ECS
    participant L as New leader
    participant C as Coordinator

    A->>AAS: ALARM
    AAS->>API: PATCH desiredCapacity
    API->>X: invoke
    X->>E: UpdateService, desired count 0 to 1 (three services)
    E-->>L: start shard-N-a, -b, -c
    L->>C: report followers, join the ring
    C->>C: move the keys
    loop until desired = actual
        AAS->>API: GET
        API-->>AAS: desiredCapacity, actualCapacity, scalingStatus
    end
```

The ops agent of [ADR-0015](0015-ops-agent.md) changes shards through the same
executor, after the user approves: the webhook invokes it directly. So the
checks of the executor (minimum, maximum, cooldown) apply to Application Auto
Scaling and to the agent alike.

What changes in the code:

- All shards up to the maximum are written in the IaC. `iac/app.yaml` takes
  their numbers from a parameter, for example `ShardIds: 1,2,3,4`, and a loop
  (`Fn::ForEach`) makes the replica stacks from `iac/replica.yaml`. The
  length of the list is the maximum number of shards.
- `iac/replica.yaml` gets a parameter for the desired count of its service.
  The shards up to the minimum get 1, the others get 0, so they exist but run
  no tasks.
- The minimum and the maximum are also set when the scalable target is
  registered, with the same numbers.
- Scaling changes the number of shards, not the number of replicas of a
  shard: each shard keeps one leader and two followers
  ([ADR-0008](0008-replica-synchronisation.md)).

Scale in is not done by Application Auto Scaling: there is no scale-in policy
and no second alarm. The ops agent removes a shard (`remove_shard`, after the
user approves) through the same executor. A shard that stops serves no keys, so
the executor first asks the coordinator to move the keys of the highest running
shard, and only then sets the desired count of its three services to 0. During
the migration reads continue and writes wait. The algorithm is decided in
[ADR-0018](0018-rebalancing.md).

## How a shard is started: options

1. **Change `ShardIds` of the live stack with `UpdateStack`.** The code adds
   a number and CloudFormation creates the replica stacks. The stack in AWS
   then differs from the template in git. A deploy with the default list
   would delete the stacks of the added shard. The creation takes minutes,
   and it runs at the peak of the load.
2. **A separate stack for each shard.** `PATCH` calls `CreateStack`. A deploy
   of the root stack cannot delete these stacks, but `delete-stack capstone`
   does not remove them either, so a cleanup script is needed to recreate
   the system from IaC.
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

Decision: accept it. A deploy during a high load is rare. If the alarms are
still in ALARM, the policy adds the shards again.

Other options:

- **Omit `DesiredCount` from the template.** CloudFormation then keeps the
  existing count on updates. But a service created without it starts with 1
  task, so all shards up to the maximum run from the start and there is
  nothing to scale.
- **The deploy passes the current counts as a parameter.** The count lives in
  two places again, the live services and the parameter.

## Why one alarm

The p99 of the coordinator covers the whole path, the coordinator included.
In the Fargate benchmark the coordinator task was at 100% CPU and each shard
task at 4–7% ([Benchmark](../docs/Benchmark.md)). If the coordinator is the
limit, a new shard does not lower the p99.

Options:

1. **The p99 alarm alone.** This is what M5 asks for.
2. **The p99 alarm and a shard alarm in a composite alarm.** The policy would
   not fire when the coordinator is the limit. But a composite alarm cannot
   have an Application Auto Scaling action: it can notify SNS, invoke a
   Lambda function, or create a Systems Manager OpsItem or incident
   ([CloudWatch alarm actions](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/alarm-actions.html)).
   The shard alarm also needs a threshold that we do not have: the benchmark
   has no CPU or shard latency for the replicated stack.

Chosen: the p99 alarm alone.

## Known drawbacks

- **The coordinator is the limit.** In the benchmark the coordinator was at
  100% CPU and the shards at 4–7%, so a third shard may not lower the p99. The
  alarm then stays in ALARM and the policy adds shards up to the maximum.
  Task 5.1 of the change checks whether the p99 falls after the shard joins.
- **Joining blocks writes.** `/join-shard` closes the write gate of the
  coordinator while it migrates the keys, so write requests wait and reads
  continue ([ADR-0018](0018-rebalancing.md)). A shard is
  added when the p99 is already high, so the p99 grows for the time of the
  migration. The damage is bounded by the maximum number of shards.

## Considered options for the mechanism

1. Application Auto Scaling with a custom resource.
2. CloudWatch alarm, SNS, and a Lambda function.

### Application Auto Scaling with a custom resource (chosen)

We register the number of shards as a scalable target in the namespace
`custom-resource`. The resource ID is the URL of an API Gateway endpoint
that we write. AWS supports target tracking, step scaling, and scheduled
scaling for it, with a minimum and a maximum. The endpoint has two methods
on `/scalableTargetDimensions/{id}`:

- `GET` returns `desiredCapacity`, `actualCapacity`, and `scalingStatus`
  (`Pending`, `InProgress`, `Successful`, `Failed`).
- `PATCH` receives `desiredCapacity`.

Calls are signed with SigV4. AWS creates the service-linked role
`AWSServiceRoleForApplicationAutoScaling_CustomResource` when the target is
registered.

**Pros**
- The policy, the minimum and the maximum, and the history of scaling
  actions come from AWS.
- `scalingStatus` can be `InProgress` during a long migration.
- The decision does not depend on a language model, so a model outage does
  not stop scaling during a spike.

**Cons**
- We still write the endpoint and the code behind `PATCH` that changes the
  shards.
- The endpoint contract comes from the sample repository
  `aws-auto-scaling-custom-resource`, not from the AWS user guide. The
  repository does not state how often AWS calls `GET`, what it does while
  the status is `Pending` or `InProgress`, the timeout of a call, or whether
  it limits `desiredCapacity` to the minimum and the maximum. We must
  measure this.
- An API Gateway REST API with SigV4 is one more component to run.

### CloudWatch alarm, SNS, and a Lambda function

The existing p99 alarm of `iac/monitoring.yaml` sends a message to SNS, and
a Lambda function changes the shards.

**Pros**
- The alarm already exists.
- No API Gateway endpoint and no dependency on the sample repository.

**Cons**
- The Lambda function must also keep the minimum and the maximum, and the
  pause between two actions. An alarm that fires again while a migration
  runs would add another shard.

## Open points

Numbers and checks that this ADR does not have yet:

- **Minimum and maximum** number of shards, **cooldown**, and the **N
  minutes** and the p99 level after which the ops agent may propose
  `remove_shard` (template parameters of the ops agent).
- **Endpoint behaviour** from the Cons above: how often AWS calls `GET`,
  what it does while the status is `InProgress`, the timeout of a call,
  whether it limits `desiredCapacity`.
- **Packaging.** `aws cloudformation package` (CLI 2.35.21) finds the
  `TemplateURL` inside `Fn::ForEach` and tries to upload the child
  template. Not checked: that the packaged template has the S3 URL and that
  the stack deploys.
- **Deploy resets the count.** The documentation says that CloudFormation
  sets `DesiredCount` from the template on each update of a service. Check
  it on a stack with a scaled-out shard: after a deploy, its tasks stop and
  the shard leaves the ring.
- **Cooldown state of the executor.** The executor checks a cooldown for
  Application Auto Scaling and for the ops agent, so it must know the time of
  the last change. Decided: it reads the ECS service events of the shard
  services. Both actors change a shard through `UpdateService`, so one source
  sees both, and the executor keeps no state of its own. Not checked: ECS keeps
  only the latest events of a service, so a cooldown longer than that can miss
  the last change. The cooldown of the scaling policy in AWS is a second,
  separate cooldown.
- **Refused `PATCH`.** When the executor refuses a change (maximum or minimum
  reached, cooldown), `PATCH` returns the current `desiredCapacity` and the
  reason. Not checked: what `GET` reports as `scalingStatus`, and how
  Application Auto Scaling reacts to `Failed` and to an error response.
- **Joined shards.** The coordinator has no endpoint that reports the shards
  that have joined the ring. `GET` needs one.
