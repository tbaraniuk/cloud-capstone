# ADR-0001: Infrastructure as Code tool

- **Milestone:** M1 — Infrastructure setup


## Glossary

- **Stack:** the set of AWS resources that CloudFormation creates, updates,
  and deletes together from one template.
- **Change set:** a preview of what an update would create, change, or
  delete, shown before it is applied.
- **Drift:** a resource that someone changed by hand, so it no longer matches
  the code.
- **State file:** the record of which real resources belong to the code.
  Terraform keeps it in a file that you own. CloudFormation keeps it inside
  AWS.
- **HCL (HashiCorp Configuration Language):** the language of Terraform and
  OpenTofu files.
- **BSL (Business Source License), MPL (Mozilla Public License):** two
  licences. BSL is source-available with limits on competing products. MPL is
  open source.

## Context

All infrastructure must be described in code, torn down, and recreated
from that code alone. From M2 a CI/CD pipeline deploys it.

- **AWS only.** Everything runs in the AWS Academy sandbox.
- **Short-lived sandbox.** Credentials expire after about 4 hours and the
  lab can be reset, so anything stored next to the infrastructure (for
  example a state file) can be lost.
- **Small system.** Low setup cost matters more than multi-cloud support.

## Decision

Use **AWS CloudFormation** with YAML templates, deployed with the AWS CLI.

1. AWS holds the state: nothing to create first, lock, or lose on a
   sandbox reset.
2. Change sets and drift detection are built in.
3. Automatic rollback on failed deploys.
4. Only the AWS CLI is needed.
5. AWS only, so multi-cloud gives nothing.

### Consequences

- Verbose YAML. If it grows too large, [AWS CDK](https://aws.amazon.com/cdk/) (Cloud Development Kit) can
  generate the same CloudFormation stacks.
- Slow deletes will show in the recreatability timing.
- Non-AWS resources (for example Datadog in M4) cannot be managed by
  CloudFormation.

## Declarative vs procedural

**Declarative:** you describe the end state. An engine compares it with
what exists and decides what to create, update, or delete. Re-running
changes nothing; removing code removes the resource.

**Procedural:** you write the steps in order. You handle existence checks,
updates, and deletes yourself.

```yaml
# Declarative (CloudFormation)
Resources:
  DataBucket:
    Type: AWS::S3::Bucket
    Properties:
      BucketName: capstone-data
```

```bash
# Procedural (AWS CLI)
if ! aws s3api head-bucket --bucket capstone-data 2>/dev/null; then
  aws s3api create-bucket --bucket capstone-data
fi
```

| Category | Tools |
|---|---|
| Declarative | CloudFormation, Terraform, OpenTofu, Crossplane, Bicep / ARM (Azure Resource Manager) |
| Declarative engine, general-purpose language | Pulumi, AWS CDK |
| Procedural | Ansible, AWS CLI / SDK scripts |

Declarative suits infrastructure better: safe re-runs, change preview,
drift detection, and the code diff is the infrastructure diff. The engine
is not always the cloud: CloudFormation, Bicep / ARM, and Crossplane run it
as a service; Terraform, OpenTofu, and Pulumi run it in the CLI and keep a
state file that you own.

## Considered options

**[CloudFormation](https://aws.amazon.com/cloudformation/)** — AWS native, YAML / JSON templates deployed as stacks.
You describe only what should exist. AWS works out the rest: what to
create, update, replace, or delete, in which order, and how to roll back
if a step fails. You never write that update logic. AWS also stores the
state, previews changes with change sets, and detects drift when someone
edits a resource by hand. Cons: AWS only, verbose, slow, unclear errors.

**[Terraform](https://developer.hashicorp.com/terraform)** — HCL (HashiCorp Configuration Language), many providers (AWS, Azure, GCP, Datadog, GitHub).
`plan` / `apply`. You host and lock the state file (for example in S3).
No automatic rollback. BSL licence since 2023.

Terraform is declarative too, so you never write the update logic. The
difference from CloudFormation is where that logic runs: the engine runs
in your CLI or CI runner, and its memory is a state file that you own.

What happens on `terraform apply` after one attribute changes:

1. **Lock.** The state file is locked in the backend (S3 lockfile or a
   DynamoDB table), so two applies cannot run at once.
2. **Refresh.** For every resource in the state, the provider plugin (for
   example `hashicorp/aws`) calls the AWS API and reads its real
   settings.
3. **Diff.** Terraform compares the `.tf` code, the state file, and the
   real settings.
4. **Plan.** The provider schema decides the action for each resource.
   Attributes that cannot change in place (`ForceNew`) force a
   replacement.

   ```
   ~ aws_instance.app       update in-place   (instance_type changed)
   -/+ aws_instance.app     replace           (ami changed)
   + aws_subnet.new         create
   - aws_eip.old            destroy
   ```

5. **Apply.** The CLI calls the AWS APIs itself (`ModifyInstanceAttribute`,
   `RunInstances`, `TerminateInstances`), following the dependency graph,
   up to 10 resources in parallel.
6. **Write state.** After each resource succeeds, its IDs and attributes
   are written to the state file. Then the lock is released.

Example: changing `instance_type` from `t3.micro` to `t3.small` is an
in-place update, so the CLI stops the instance, modifies the type, and
starts it again. Changing `ami` is a replacement: by default Terraform
destroys the old instance first and then creates the new one, unless
`lifecycle { create_before_destroy = true }` is set.

**Failure halfway.** CloudFormation rolls the stack back to its last
working state. Terraform does not roll back: resources created so far
stay and are recorded in the state, the failed one is not. You fix the
code and run `apply` again, and it continues from where it stopped.

**Drift.** Terraform's refresh on every `plan` notices manual changes and
plans to restore the code's values. In CloudFormation, drift detection is
a separate operation; a normal update does not notice manual changes.

| | CloudFormation | Terraform |
|---|---|---|
| Decides update vs replace | AWS resource spec | Provider plugin schema |
| Calls the AWS APIs | AWS service | Your CLI or CI runner |
| State lives | Inside AWS | Your state file |
| A failure leaves | Rolled-back stack | Partial state, re-apply to finish |

If the state file is lost, for example on a sandbox reset, Terraform no
longer knows the resources exist, and the next apply tries to create
duplicates.

The **Business Source License (BSL 1.1)** is source-available, not open
source. HashiCorp moved Terraform to it from MPL (Mozilla Public License) 2.0 in
August 2023.

- **Allows:** reading, modifying, and redistributing the code, and using
  Terraform in production, including commercially, to manage your own
  infrastructure.
- **Restricts:** offering a product that competes with HashiCorp, for
  example a hosted Terraform service or a commercial product that embeds
  Terraform.
- **Change date:** each release converts to MPL 2.0 four years after it
  is published.

For this project the restriction changes nothing. The licence change is
why OpenTofu was forked.

**[OpenTofu](https://opentofu.org/)** — Open-source (MPL 2.0) fork of Terraform under the Linux
Foundation. Same HCL and providers, adds state encryption. Same state
trade-offs as Terraform.

**[Pulumi](https://www.pulumi.com/)** — Infrastructure in TypeScript, Python, Go, C#, or Java. The
program builds the desired state, the engine diffs it. State in Pulumi
Cloud or S3. Multi-cloud. No automatic rollback.

**[Ansible](https://docs.ansible.com/)** — YAML playbooks of ordered tasks over SSH. Made for
configuring servers. No state file; removing a task does not remove the
resource. Weak for VPCs and subnets.

**[Crossplane](https://www.crossplane.io/)** — Cloud resources as Kubernetes objects. Controllers fix
drift continuously. Needs a running cluster first. Too heavy here.

**[Bicep](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/overview) / [ARM](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/overview)** — Azure's native IaC, the Azure counterpart to
CloudFormation. Azure stores the state, `what-if` previews changes. Azure
only.

| Tool | Paradigm | State held by | Clouds | Auto rollback |
|---|---|---|---|---|
| CloudFormation | Declarative | AWS | AWS | Yes |
| Terraform | Declarative | You | Many | No |
| OpenTofu | Declarative | You | Many | No |
| Pulumi | Declarative engine | You or Pulumi Cloud | Many | No |
| Ansible | Procedural | None | Many | No |
| Crossplane | Declarative, continuous | Kubernetes | Many | Keeps retrying |
| Bicep / ARM | Declarative | Azure | Azure | Optional |
