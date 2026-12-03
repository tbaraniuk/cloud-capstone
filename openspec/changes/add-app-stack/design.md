## Context

See proposal.md - Why. `root.yaml` creates only the network stack, which
already outputs the VPC and subnet IDs. The sandbox has no role for ECS
and forbids `iam:CreateRole` (`docs/AppSandbox.md`).

## Goals / Non-Goals

**Goals:** meet the `app-stack` spec with the smallest set of resources.

**Non-Goals:** automatic deploy, updating the containers from a pipeline, load balancer, autoscaling, the benchmark runner,
keeping shard data (M3).

## Decisions

ADR-0007 fixes EC2, three instances, Docker with one image from ghcr.io,
fixed private IPs, and EFS.

- **Instances:** three `t3.micro` in the private subnet. The containers
  start with `--restart unless-stopped`.
- **UserData** installs Docker, pulls the image, and starts the container.
  On the coordinator it also mounts EFS.
- **Image tag** is a stack parameter. CI tags the image with the commit
  SHA. The workflow sets it only when it creates the stack: a change would
  stop and start the instances without running the new image.
- **AMI** (Amazon Machine Image) ID is pinned: a new one would replace the
  instances, and a replacement cannot take a fixed IP that is still in use.
- **Bastion:** a `t3.micro` in the public subnet. SSH is allowed only from
  an address given as a parameter. It is also the client for
  verification. *Alternatives:* EC2 Instance Connect Endpoint (not
  verified in the sandbox); SSM Session Manager (needs a role).
- **SSH key pair** is created outside the stack and passed as a parameter.
- **Deploy** of the stack is a GitHub Actions workflow started by hand,
  with the sandbox credentials in GitHub Secrets. *Alternative:* deploy on
  each push; it fails when the lab session has expired.
- **New version:** over SSH, `docker pull` and restart the container.
  *Alternatives:* replace the instances (a new instance cannot take a
  fixed IP that is still in use); delete and deploy the stack (loses all
  data).
- **Port 8080** for the coordinator and the shards.
- **Client security group** is the group of the bastion. The coordinator
  allows it. *Alternative:* allow the whole VPC; then anything in the VPC
  could register a shard.
- **EFS is deleted with the stack.** *Alternative:* `Retain`; a new stack
  would not use the old disk without extra work.

## Risks / Trade-offs

- [The sandbox may forbid EFS or something else that `--dry-run` did not
  cover] → Deploy early. If EFS fails, revisit ADR-0007.
- [A change of UserData does not run again on an existing instance] →
  Update over SSH. Revisit with CD.
- [The address allowed for SSH may change] → Update the stack parameter.
- [Downtime on each update] → Accepted.
- [A restart of a shard loses its data] → Accepted until M3.
- [`t3.micro` may limit the benchmark] → Change the type and record it with
  the results.

## Migration Plan

Let CI push the image to ghcr.io, make the package public, then deploy
`root.yaml`. Rollback: run the previous image tag on the instances.
