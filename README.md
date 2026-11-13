# Cloud Capstone

## 1st Milestone

What have been done:
- Created managed policy for reading EC2 resources;
- Created role for reading only EC2 resources using managed policy;
- Using stack nested layer created the VPC with private and public subnets;

## Deploy

Credentials come from `.env` (copied from Learner Lab → AWS Details → AWS CLI):

```bash
set -a; source .env; set +a
```

`root.yaml` references `network.yaml` by a local path, so the child template
is uploaded to S3 first:

```bash
aws s3 mb s3://capstone-cfn-templates-1
aws cloudformation package --template-file iac/root.yaml --s3-bucket capstone-cfn-templates-1 --output-template-file iac/packaged.yaml
aws cloudformation deploy --template-file iac/packaged.yaml --stack-name capstone
```
