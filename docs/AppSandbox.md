# Sandbox для app stack (задача 1.1)

Дата: 2026-12-04. Регіон: us-east-1. Користувач під роллю `voclabs`.

## Доступ на читання

| Команда | Результат |
|---|---|
| `aws ecs list-clusters` | дозволено, порожньо |
| `aws ecr describe-repositories` | дозволено, порожньо |
| `aws servicediscovery list-namespaces` | дозволено, порожньо |
| `aws efs describe-file-systems` | дозволено, порожньо |

Створення ресурсів у цих сервісах не перевірено.

## Ролі

`aws iam get-role --role-name LabRole` повертає `NoSuchEntity`.

```bash
aws iam list-roles --query "Roles[?contains(to_string(AssumeRolePolicyDocument), 'ecs-tasks.amazonaws.com')].RoleName"
```

Результат: `[]`. Ролі, якій довіряє `ecs-tasks.amazonaws.com`, немає.

`aws iam list-roles` також не показує `AWSServiceRoleForECS`.

## EC2 і EFS

- `aws ec2 run-instances --dry-run` (`t3.micro`): дозволено. Під час deploy
  стека `capstone` instances справді створилися.
- Deploy стека `capstone`: `FileSystem` отримав `AccessDenied` на
  `elasticfilesystem:CreateFileSystem`. Створювати EFS не можна.
