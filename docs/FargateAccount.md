# Перевірка акаунта для ECS Fargate (задача 1.1)

Дата: 2026-12-09. Регіон: eu-north-1. Користувач `claude` з політикою
`ReadOnlyAccess`.

## Регіони

SCP (service control policy) організації AWS забороняє `ec2:DescribeKeyPairs`
і `cloudformation:ListStacks` у us-east-1 і eu-central-1. У eu-north-1 ці
виклики проходять. Стек розгортаємо в eu-north-1.

## Читання в eu-north-1

| Команда | Результат |
|---|---|
| `aws ecs list-clusters` | дозволено, порожньо |
| `aws efs describe-file-systems` | дозволено, порожньо |
| `aws ssm describe-instance-information` | дозволено, порожньо |
| `aws iam list-roles` | дозволено |
| `aws servicediscovery list-namespaces` | відмова: `no identity-based policy allows` |

Відмова для Cloud Map йде від політики користувача (`ReadOnlyAccess` її не
покриває), а не від SCP.

## Не перевірено

Створення кластера ECS, файлової системи EFS, namespace Cloud Map і двох ролей
(`ecs-tasks.amazonaws.com` та роль для ECS Exec). Користувач `claude` не має
прав на запис. Перевірка відбудеться під час першого deploy (задача 4.1).
