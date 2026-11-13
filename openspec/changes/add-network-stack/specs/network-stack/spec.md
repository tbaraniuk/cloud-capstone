## Purpose

Defines the root CloudFormation stack and its network child stack: the
VPC, subnets, and routing that every other component of the system runs in.

## ADDED Requirements

### Requirement: Root stack owns the network as a nested stack
The root template SHALL create the network as a child stack of type
`AWS::CloudFormation::Stack`. The whole infrastructure SHALL be deployed
and deleted with one command against the root stack.

#### Scenario: Deploy from root
- **WHEN** the packaged root template is deployed with `aws cloudformation deploy`
- **THEN** the root stack and the network child stack reach `CREATE_COMPLETE` (or `UPDATE_COMPLETE`)

#### Scenario: Delete from root
- **WHEN** the root stack is deleted
- **THEN** the network child stack and all its resources are deleted, and no resource from the network template remains in the account

### Requirement: VPC address range
The network stack SHALL create one VPC with the primary CIDR block
`10.0.0.0/16`.

#### Scenario: VPC CIDR
- **WHEN** the network stack is created
- **THEN** the VPC's primary CIDR block is `10.0.0.0/16`

### Requirement: Subnets
The network stack SHALL create subnet `public-a` with CIDR `10.0.0.0/24`
and subnet `private-a` with CIDR `10.0.10.0/24`, both in the same
Availability Zone. It SHALL NOT create `private-b` (`10.0.11.0/24`),
which is reserved for M3.

#### Scenario: Subnets created
- **WHEN** the network stack is created
- **THEN** exactly two subnets exist in the VPC, with CIDR blocks `10.0.0.0/24` and `10.0.10.0/24`, in the same Availability Zone

### Requirement: Public subnet routing
The network stack SHALL attach an IGW (Internet Gateway) to the VPC. The
route table of `public-a` SHALL send `0.0.0.0/0` to the IGW.

#### Scenario: Public default route
- **WHEN** the route table associated with `public-a` is inspected
- **THEN** it has a `local` route for `10.0.0.0/16` and a `0.0.0.0/0` route whose target is the IGW

### Requirement: Private subnet routing
The network stack SHALL create a NAT Gateway in `public-a` with an
Elastic IP. The route table of `private-a` SHALL send `0.0.0.0/0` to the
NAT Gateway and SHALL have no route to the IGW.

#### Scenario: Private default route
- **WHEN** the route table associated with `private-a` is inspected
- **THEN** it has a `local` route for `10.0.0.0/16` and a `0.0.0.0/0` route whose target is the NAT Gateway

#### Scenario: Outbound internet from private subnet
- **WHEN** an instance in `private-a` without a public IP opens a connection to an internet address
- **THEN** the connection succeeds through the NAT Gateway

### Requirement: Network outputs
The network stack SHALL expose the VPC ID, the `public-a` subnet ID, and
the `private-a` subnet ID as stack outputs, so the root stack can pass
them to other child stacks with `!GetAtt`. It SHALL NOT use `Export`.

#### Scenario: Outputs available to root
- **WHEN** the network child stack is `CREATE_COMPLETE`
- **THEN** its outputs contain the VPC ID, the `public-a` subnet ID, and the `private-a` subnet ID, and none of them has an export name
