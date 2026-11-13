@AGENTS.md

## Environment: AWS Academy sandbox

Source: `Cloud_Architectures_Syllabus_Draft.pdf`.

- All AWS hands-on work runs in the AWS Academy sandbox. No personal cloud
  accounts or credit cards.
- Flipped materials and graded knowledge checks are delivered via the AWS
  Academy Canvas course (Cloud Architecting v3.0 plus selected Generative AI
  Foundations modules).
- Kubernetes practices run locally (minikube/kind).
- The sandbox comes with a pre-provisioned `LabRole`. M1 starts with
  dissecting it: document what it can and cannot do.
- The sandbox restricts live IAM. IAM policies are designed as IaC templates
  and validated as code.
- The sandbox has a credit ceiling. Budgets are calculated against it.
