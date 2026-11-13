# Quota

A service quota - maximum rate of an action, that AWS allows in one account and one Region. 

Region: us-east-1

Necessary services: VPC, EC2, EBS (диск)
Additionaly: S3 for CloudFormation.

AWS Default Quota -- стандартний, який призначається для всіх акаунтів по дефолту;
Applied account-level quota value -- призначені саме для цього аканута.

VPC (тут дефолтні та account-level однакові):
    - Subnets -- 200;
    - IPv4 CIDR blocks per VPC -- 5;
    - Elastic IP address quota per NAT gateway -- 2;
    - Network Address Usage -- 64,000;
    - VPCs per Region -- 5.

EC2:
    - Running On-demand Standard instances -- 256;

EBS (Amazon Elastic Block):
    - Storage for General Purpose SSD (gp2) volumes, in TiB -- 50.


Possible limitation: the storage of EBS, number of running on-demand instances.