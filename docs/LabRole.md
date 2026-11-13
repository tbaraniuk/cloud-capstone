# IAM

## Checking LabRole permissions

Дивився у sandbox, там був лише один користувач і одна managed policy.

![alt text](../image.png)
![alt text](../image-1.png)
![alt text](../image-2.png)
![alt text](../image-3.png)

LabRole ролі не було знайдено. Користувач був під роллю voclabs. Перевіряв через CLI також додатково через UI.

Користувач має явні Allow доступи також має обмеження до певних ресурсів (DynamoDB, EC2...).

## Readonly-policy

Створення managed policy, яка дозволяє лише переглядати метадані EC2-інстансів, security groups і мережі (VPC, subnets, IGW, NAT Gateway, Elastic IP, route tables). Дії перелічені явно, без wildcard: `ec2:DescribeInstances`, `ec2:DescribeSecurityGroups`, `ec2:DescribeVpcs`, `ec2:DescribeSubnets`, `ec2:DescribeInternetGateways`, `ec2:DescribeNatGateways`, `ec2:DescribeAddresses`, `ec2:DescribeRouteTables`. Через Output ми отримуємо ARN політики, щоб передати його в роль.

## Readonly-role

Створення ролі для прочитання всіх EC2, тобто ми перевикористовуємо managed-policy, що створили у попередньому завданні. Можемо дати доступ користувачам, які є у нашому акаунті. ARN політики передаємо через параметр `PolicyResources`.

Припущення (не перевірено): sandbox відмовить створити роль, бо LabRole не має дозволу `iam:CreateRole`.

aws: [ERROR]: An error occurred (AccessDenied) when calling the CreateRole operation: User: arn:aws:iam::336773167528:user/awsstudent is not authorized to perform: iam:CreateRole on resource: arn:aws:iam::336773167528:role/test-create-role because no identity-based policy allows the iam:CreateRole action.