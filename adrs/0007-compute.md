# ADR-0007: Compute

- **Milestone:** M2 — Sharding the load

## Glossary

- **EC2 (Elastic Compute Cloud):** virtual machines that we create and manage.
- **Fargate:** runs containers on servers that AWS manages.
- **Task definition / task / service:** see [How ECS and Kubernetes
  work](#how-ecs-and-kubernetes-work).
- **Cloud Map:** the AWS service where ECS registers tasks under a stable DNS
  name.
- **EFS (Elastic File System):** a network disk that survives the replacement
  of a task.
- **IAM role:** the permissions that an AWS service or a task acts with.
- **Task execution role:** the role that ECS uses to pull the image and write
  logs.
- **Kubernetes, EKS:** an orchestrator that runs in any cloud, and the AWS
  service that runs its control plane.

## Context

The coordinator and the shards must run in the private subnet. We must
decide what runs them and how a new version is deployed.

The first version of this ADR chose EC2, because the AWS Academy sandbox
denied `iam:CreateRole`, and Fargate needs a role that trusts
`ecs-tasks.amazonaws.com` (see [the check](../docs/AppSandbox.md)). The
project now runs in a personal AWS account (region eu-north-1), where we can
create this role.

## Decision

**ECS on Fargate** (option 3).

- **ECS** (Elastic Container Service) is the orchestrator. We tell it which
  containers must run, and it starts them and replaces a failed one.
- **Fargate** is the way ECS gets its servers. AWS runs the virtual machines
  under the containers, and we never see, patch, or scale them.
- With ECS on EC2 (option 2) the orchestrator is the same, but the virtual
  machines are ours.

How we run it:

- One ECS service per node: the coordinator and each shard replica, with one
  task each.
- Each task runs one container from the same Docker image. The image is public
  on ghcr.io (GitHub Container Registry).
- AWS Cloud Map gives each service a stable DNS name. The nodes find each
  other by name, not by IP.
- The coordinator files are on EFS (Elastic File System).
- A deploy passes the commit SHA as the image tag. A new tag makes a new task
  definition revision, and ECS replaces the tasks.

## How ECS and Kubernetes work

Both are services (an API and a scheduler) that keep the **desired state**
equal to the **actual state**. We declare what must run. The service
compares it with what runs, in a loop, and starts or stops tasks to close
the difference. Failures need no special handling: a failed task is just a
difference to close.

**ECS**

- A **task definition** is the template: the image, CPU, memory, and
  environment variables.
- A **task** is one running copy of a task definition: one or more
  containers on one machine, with one IP.
- A **service** holds the desired state: "keep N tasks of this task
  definition running". The service scheduler counts the running tasks. If
  there are fewer than N, it starts new ones. If a deploy changes the task
  definition, it replaces the tasks.
- A **cluster** groups the services.
- The machines under the tasks are the **nodes**. On Fargate AWS runs them
  and we do not see them.

**Kubernetes**

- A **pod** is the same as a task: one or more containers on one node, with
  one IP.
- A **Deployment** holds the desired state, like an ECS service: "keep N
  pods running". A controller compares the running pods with N and starts or
  stops pods. A **StatefulSet** does the same, but each pod keeps its own
  name and its own disk, which suits a shard.
- A **node** is a machine in the cluster. The cluster has its own control
  plane (the API and the scheduler), and the scheduler chooses a node for
  each pod.
- It runs in any cloud or locally. On AWS it is EKS (Elastic Kubernetes
  Service), and its pods can also run on Fargate.

## Considered options

The application is a Docker image in every option, so the choice of compute
does not change how the application is built.

### Option 1: EC2

We create virtual machines and run the containers on them.

**Pros**
- A stable virtual machine. It keeps its IP address and its disk while it
  lives, and it is easy to manage and debug: we open a shell on it and see
  the processes and the files.
- A fixed price: we pay for the instance by the hour, whether it is busy or
  not, so the bill is easy to predict. We expect it to be cheaper than
  Fargate for a constant load. We did not compare the prices.

**Cons**
- Not flexible. The instance has a fixed size, and to scale we create a new
  instance, install Docker on it, and add it to the system. This is much
  slower than starting a new task, so scaling out is hard.
- We pay for the whole instance when the load is low.
- We install and update Docker on the instance, and restart failed
  containers ourselves.
- UserData does not run again on update, so deploying a new version needs
  its own mechanism.

### Option 2: ECS on EC2

ECS runs the containers on virtual machines that we create.

**Pros**
- Same deploy model as Fargate.

**Cons**
- We manage and pay for the instances.
- The instances need their own IAM instance profile.

### Option 3: ECS on Fargate

ECS runs the containers, and AWS provides the servers under them.

**Pros**
- A failed container is replaced automatically.
- No servers to create, patch, or scale.
- A new version is a new image. The same image runs locally and in
  Fargate, so the infrastructure does not affect how the application is
  built and deployed.

**Cons**
- We pay for the CPU and memory of each task for every second it runs. We
  expect this to cost more than an EC2 instance for a constant load. We did
  not compare the prices.
- Needs a task execution role to pull the image and write logs to
  CloudWatch.
- A new task gets a new IP address and an empty disk.

### Option 4: Kubernetes on AWS (EKS)

Kubernetes runs the containers as pods on nodes. On AWS, EKS (Elastic
Kubernetes Service) runs the control plane, and the nodes are EC2 instances
or Fargate.

**Pros**
- A StatefulSet gives each shard replica a stable name and its own disk. In
  ECS we do this by hand: one service per node, Cloud Map, and EFS.
- Portable. The same manifests run in any cloud and locally (minikube,
  kind).
- Finer control of where pods run, and a large ecosystem (operators, Helm).

**Cons**
- We pay a fixed fee for each cluster, even when nothing runs. The upgrades
  of the cluster version are ours.
- AWS integration needs extra components: IAM roles for pods, a load
  balancer controller, a storage driver for EFS.
- Two ways to deploy: CloudFormation creates the cluster, and manifests
  (applied with kubectl) create the workloads.
- We use none of the portability: the project is AWS only
  ([ADR-0001](0001-iac-tool.md)).

### Option 5: ECS Managed Instances

ECS runs the containers on EC2 instances, like option 2, but AWS creates,
patches, replaces, and scales the instances. We only set the requirements
(vCPU, memory, CPU architecture). It is a newer launch type, announced in
September 2025.

**Pros**
- Real EC2 instances without managing them ourselves, unlike option 2.
- The price is the EC2 price of the instance, so it is fixed for a constant
  load, like option 1.
- Instances can be chosen by requirements, for example with a GPU, which
  Fargate does not allow.

**Cons**
- A management fee per instance on top of the EC2 price.
- We do not choose or see the exact instance, so we have less control than
  in options 1 and 2.
- The newest launch type, with less experience and fewer examples than
  Fargate.

## Consequences

- A replaced task has a new IP, so the nodes use the Cloud Map names.
- A replaced shard replica starts with an empty disk and catches up
  ([ADR-0008](0008-replica-synchronisation.md),
  [ADR-0009](0009-log-structure.md)).
- A replaced coordinator keeps its tables and the list of shards, because
  they are on EFS.
- On a deploy the old task stops before the new one starts, so two
  coordinators never write to the same files. Each deploy has a short
  downtime.
