# ADR-0003: CIDR addressing scheme

- **Milestone:** M1 — Infrastructure setup

## Glossary

- **Public subnet / private subnet:** a public subnet has a route to the
  internet through the IGW (Internet Gateway). A private subnet has no such
  route, so nothing from the internet can reach it.
- **NAT Gateway (Network Address Translation):** lets machines in a private
  subnet open connections to the internet. Only the replies come back in.
- **Route table:** the rules that say where the traffic of a subnet goes.
- **Availability Zone:** one data centre of a region. Resources in two zones
  survive the loss of one.

## Context

The network stack (ADR-0002) holds one VPC with public and private
subnets. This ADR decides the address ranges of the VPC and each subnet.

### Limitation

The CIDR (Classless Inter-Domain Routing) addressing scheme can be
defined only once (AWS has no API to
change the primary CIDR block of a VPC or the CIDR block of a subnet
after creation. Every IP already assigned to a network interface comes
from that range, so the only way to change it is to delete and recreate
the VPC or subnet together with everything in it. A VPC can get extra
secondary CIDR blocks, but the primary block stays as it was).

Sources:

- [VPC CIDR blocks](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-cidr-blocks.html):
  "You cannot increase or decrease the size of an existing CIDR block."
- CloudFormation marks `CidrBlock` as "Update requires: Replacement" on
  both [`AWS::EC2::VPC`](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/aws-resource-ec2-vpc.html)
  and [`AWS::EC2::Subnet`](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/aws-resource-ec2-subnet.html).
  Changing it in the template deletes the resource and creates a new one.
- [Amazon VPC quotas](https://docs.aws.amazon.com/vpc/latest/userguide/amazon-vpc-limits.html):
  5 IPv4 CIDR blocks per VPC (primary plus secondary), adjustable up
  to 50.

### Minimum resources in the public subnet

- **NAT Gateway.** Gives the private subnet outbound internet access.
  Uses one private IP from the public subnet.

### Minimum resources in the private subnet

- **Coordinator** ×1. Receives client requests and routes them to
  shards.
- **Shards** ×2. Hold the data.
- **YCSB runner** ×1. Runs [YCSB (Yahoo! Cloud Serving Benchmark)](https://github.com/brianfrankcooper/YCSB),
  a benchmark tool for key-value stores, from inside the VPC.

### AWS restrictions

**VPC** (`AWS::EC2::VPC`) —
[VPC CIDR blocks](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-cidr-blocks.html)

- A VPC CIDR block must be between `/16` and `/28`.

**Subnet** (`AWS::EC2::Subnet`) —
[Subnet CIDR blocks](https://docs.aws.amazon.com/vpc/latest/userguide/subnet-sizing.html),
[Subnets for your VPC](https://docs.aws.amazon.com/vpc/latest/userguide/configure-subnets.html)

- A subnet CIDR block must be between `/16` and `/28` and must not
  overlap with other subnets in the VPC.
- AWS reserves 5 IPs in every subnet: the network address, `.1` (VPC
  router), `.2` (Amazon DNS), `.3` (reserved for future use), and the
  broadcast address. A `/28` has 16 addresses, 11 of them usable.

## Decision

| Name | CIDR | Usable IP range | Usable IPs | Holds |
|---|---|---|---|---|
| VPC | `10.0.0.0/16` | `10.0.0.0`–`10.0.255.255` | 65,536 in total, split between subnets | All subnets below |
| public-a | `10.0.0.0/24` | `10.0.0.4`–`10.0.0.254` | 251 | NAT Gateway |
| private-a | `10.0.10.0/24` | `10.0.10.4`–`10.0.10.254` | 251 | Coordinator, shards, YCSB runner |
| private-b | `10.0.11.0/24` | `10.0.11.4`–`10.0.11.254` | 251 | Follower replica `b` of every shard, in a second Availability Zone |
1. `/24` per subnet (251 usable IPs). Private subnets grow in later
   milestones: 3+ replicas per shard in M3, autoscaling and shard
   addition in M5. Because of the limitation above, subnets are sized
   for that growth now.
2. The third octet marks the tier: `0`–`9` public, `10`–`19` private,
   `20`+ reserved.

## How CIDR works

A CIDR block is a range of IP addresses written as `<address>/<prefix>`.
An IPv4 address has 32 bits. The prefix is the number of leading bits
that are fixed. The remaining bits are free, and each combination of
them is one address in the range. `10.0.10.0/24` fixes `10.0.10` and
covers `10.0.10.0`–`10.0.10.255`. A smaller prefix means a bigger range.

Number of IPs:

```
total  = 2^(32 - prefix)
usable = total - 5      (5 are reserved by AWS in every subnet)
```

Example: `/24` gives 256 total and 251 usable. `/28` gives 16 total and
11 usable.

Read more: [RFC 4632 (CIDR)](https://www.rfc-editor.org/rfc/rfc4632),
[VPC CIDR blocks](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-cidr-blocks.html),
[Subnet CIDR blocks](https://docs.aws.amazon.com/vpc/latest/userguide/subnet-sizing.html).

## How routing works in the private subnet

Each subnet has one route table: a list of rules, each with a
destination CIDR block and a target. The private route table:

| Destination | Target |
|---|---|
| `10.0.0.0/16` | `local` (inside the VPC) |
| `0.0.0.0/0` | NAT Gateway |

When an instance sends a request, the VPC router picks the route whose
destination contains the target IP. If several match, the one with the
longest prefix (most specific) wins.

- A shard calls the coordinator (`10.0.10.10`): `10.0.0.0/16` is the
  most specific match, so the request stays inside the VPC.
- A shard calls an address on the internet: only `0.0.0.0/0` matches,
  so the request goes to the NAT Gateway, then out through the Internet
  Gateway.
- Nothing on the internet can start a connection to a private subnet:
  the NAT Gateway only lets replies back in.

Read more: [Route tables](https://docs.aws.amazon.com/vpc/latest/userguide/VPC_Route_Tables.html),
[Route priority](https://docs.aws.amazon.com/vpc/latest/userguide/route-tables-priority.html),
[NAT gateway basics](https://docs.aws.amazon.com/vpc/latest/userguide/nat-gateway-basics.html).
