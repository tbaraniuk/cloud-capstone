## 1. Templates

- [x] 1.1 Write `iac/network.yaml` with the resources and outputs from design.md, and verify `uv run cfn-lint iac/network.yaml` reports no errors and `aws cloudformation validate-template --template-body file://iac/network.yaml` succeeds
- [x] 1.2 Write `iac/root.yaml` with the `Network` nested stack resource (`TemplateURL: network.yaml`), and verify `uv run cfn-lint iac/root.yaml` reports no errors and `aws cloudformation validate-template --template-body file://iac/root.yaml` succeeds

## 2. Static verification

- [x] 2.1 Manually check `iac/network.yaml` against the spec: CIDR literals `10.0.0.0/16`, `10.0.0.0/24`, `10.0.10.0/24`; no `10.0.11.0/24`; both subnets use `!Select [0, !GetAZs ""]`; public `0.0.0.0/0` route targets the IGW; private `0.0.0.0/0` route targets the NAT Gateway; outputs `VpcId`, `PublicSubnetAId`, `PrivateSubnetAId` have no `Export`

## 3. Deploy and live checks (optional)

- [ ] 3.1 Create the templates bucket with `aws s3 mb` and run `aws cloudformation package` on `iac/root.yaml`, and verify `packaged.yaml` has an S3 URL in `TemplateURL`
- [ ] 3.2 Deploy `packaged.yaml` as stack `capstone`, and verify the root and network stacks are `CREATE_COMPLETE`
- [ ] 3.3 Check the VPC CIDR, the two subnets (CIDR and Availability Zone), and both route tables with `aws ec2 describe-*` against the spec scenarios, and verify `10.0.11.0/24` does not exist
- [ ] 3.4 Check the network stack outputs with `aws cloudformation describe-stacks`, and verify `VpcId`, `PublicSubnetAId`, `PrivateSubnetAId` are present with no export names
- [ ] 3.5 Launch a temporary instance in `private-a` without a public IP, verify it reaches the internet through the NAT Gateway (for example `curl https://aws.amazon.com` via SSM Session Manager or instance user data), then terminate it
- [ ] 3.6 Delete stack `capstone`, record the time from delete start to `DELETE_COMPLETE`, and verify `aws ec2 describe-vpcs --filters Name=cidr,Values=10.0.0.0/16` returns no VPC
- [ ] 3.7 Redeploy from the templates, record the time to `CREATE_COMPLETE`, then delete again
