###############################################################################
# OpsBridge — single-instance EC2 deployment
#
# This is the first deployment described in the project plan: one EC2 instance
# running the production Compose stack, images pulled from ECR, Postgres on a
# dedicated EBS disk, secrets in SSM, logs in CloudWatch.
#
# It is deliberately simpler than infra/aws (ECS Fargate + RDS + ALB), which
# remains the documented managed-infrastructure extension. Trade-off, stated
# plainly: one box is a single point of failure and needs patching by hand.
#
# Nothing here has been applied. `terraform fmt` and `terraform validate` are
# the verification steps; docs/deployment.md covers the apply path.
###############################################################################

terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Configure remote state before anyone but you uses this.
  #
  # backend "s3" {
  #   bucket       = "opsbridge-terraform-state"
  #   key          = "opsbridge-ec2/terraform.tfstate"
  #   region       = "us-east-1"
  #   use_lockfile = true
  #   encrypt      = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "opsbridge"
      Environment = var.environment
      ManagedBy   = "terraform"
      Stack       = "ec2"
    }
  }
}

data "aws_availability_zones" "available" {
  state = "available"
}

data "aws_ami" "al2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

locals {
  name          = "opsbridge-${var.environment}"
  stack_dir     = "/opt/opsbridge/stack"
  data_device   = "/dev/nvme1n1"
  ssm_prefix    = "/${local.name}"
  ecr_registry  = "${data.aws_caller_identity.current.account_id}.dkr.ecr.${var.aws_region}.amazonaws.com"
  az            = var.availability_zone != "" ? var.availability_zone : data.aws_availability_zones.available.names[0]

  compose_yaml = file("${path.module}/../../docker/compose.prod.yaml")
  caddyfile    = file("${path.module}/../../docker/Caddyfile")
}

data "aws_caller_identity" "current" {}

###############################################################################
# Network — one public subnet. No NAT gateway: the instance is in the public
# subnet and its security group admits only 80/443. Shell access is through SSM
# Session Manager, so port 22 is never opened.
###############################################################################

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${local.name}-vpc" }
}

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, 0)
  availability_zone       = local.az
  map_public_ip_on_launch = true

  tags = { Name = "${local.name}-public" }
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "${local.name}-igw" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${local.name}-public-rt" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

resource "aws_security_group" "instance" {
  name        = "${local.name}-instance"
  description = "HTTP/HTTPS only; shell access via SSM"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "HTTP (ACME challenge and redirect)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${local.name}-instance" }
}

###############################################################################
# Image registry
###############################################################################

resource "aws_ecr_repository" "api" {
  name                 = "opsbridge/api"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "worker" {
  name                 = "opsbridge/worker"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "web" {
  name                 = "opsbridge/web"
  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }
}

# Keep the last 15 images per repository; unbounded ECR storage creeps.
resource "aws_ecr_lifecycle_policy" "prune" {
  for_each   = { api = aws_ecr_repository.api.name, worker = aws_ecr_repository.worker.name, web = aws_ecr_repository.web.name }
  repository = each.value

  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Keep the 15 most recent images"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 15
      }
      action = { type = "expire" }
    }]
  })
}

###############################################################################
# Object storage
###############################################################################

resource "aws_s3_bucket" "storage" {
  bucket = "${local.name}-storage"
}

resource "aws_s3_bucket_public_access_block" "storage" {
  bucket = aws_s3_bucket.storage.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "storage" {
  bucket = aws_s3_bucket.storage.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "storage" {
  bucket = aws_s3_bucket.storage.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

###############################################################################
# Secrets
###############################################################################

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "random_password" "secret_key" {
  length  = 48
  special = false
}

resource "random_password" "webhook_secret" {
  length  = 40
  special = false
}

resource "aws_ssm_parameter" "db_password" {
  name  = "${local.ssm_prefix}/db-password"
  type  = "SecureString"
  value = random_password.db.result
}

resource "aws_ssm_parameter" "secret_key" {
  name  = "${local.ssm_prefix}/secret-key"
  type  = "SecureString"
  value = random_password.secret_key.result
}

resource "aws_ssm_parameter" "webhook_secret" {
  name  = "${local.ssm_prefix}/webhook-secret"
  type  = "SecureString"
  value = random_password.webhook_secret.result
}

###############################################################################
# Logging
###############################################################################

resource "aws_cloudwatch_log_group" "app" {
  name              = "/opsbridge/${var.environment}/app"
  retention_in_days = var.log_retention_days
}

###############################################################################
# IAM — an instance role scoped to exactly what the box needs.
###############################################################################

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  name               = "${local.name}-instance"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

# ECR authentication and image pulls.
resource "aws_iam_role_policy_attachment" "ecr_read" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
}

# Session Manager, so there is no SSH key and no open port 22.
resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "instance" {
  name = "opsbridge-instance"
  role = aws_iam_role.instance.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadApplicationSecrets"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter", "ssm:GetParameters"]
        Resource = [
          aws_ssm_parameter.db_password.arn,
          aws_ssm_parameter.secret_key.arn,
          aws_ssm_parameter.webhook_secret.arn,
        ]
      },
      {
        Sid      = "TicketAttachmentsAndModel"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"]
        Resource = [
          aws_s3_bucket.storage.arn,
          "${aws_s3_bucket.storage.arn}/*",
        ]
      },
      {
        Sid      = "ShipLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
        Resource = "${aws_cloudwatch_log_group.app.arn}:*"
      },
    ]
  })
}

resource "aws_iam_instance_profile" "instance" {
  name = "${local.name}-instance"
  role = aws_iam_role.instance.name
}

###############################################################################
# Data disk — the reason the database survives a container restart.
###############################################################################

resource "aws_ebs_volume" "data" {
  availability_zone = local.az
  size              = var.data_volume_size_gb
  type              = "gp3"
  encrypted         = true

  tags = { Name = "${local.name}-data" }
}

###############################################################################
# Instance
###############################################################################

resource "aws_instance" "app" {
  ami                    = data.aws_ami.al2023.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.instance.id]
  iam_instance_profile   = aws_iam_instance_profile.instance.name

  root_block_device {
    volume_size = var.root_volume_size_gb
    volume_type = "gp3"
    encrypted   = true
  }

  user_data = templatefile("${path.module}/templates/user_data.sh.tftpl", {
    region            = var.aws_region
    stack_dir         = local.stack_dir
    data_device       = local.data_device
    ssm_prefix        = local.ssm_prefix
    ecr_registry      = local.ecr_registry
    image_tag         = var.image_tag
    api_repository    = aws_ecr_repository.api.name
    worker_repository = aws_ecr_repository.worker.name
    web_repository    = aws_ecr_repository.web.name
    domain            = var.domain
    acme_email        = var.acme_email
    s3_bucket         = aws_s3_bucket.storage.bucket
    log_group         = aws_cloudwatch_log_group.app.name
    db_user           = var.db_user
    db_name           = var.db_name
    compose_yaml      = local.compose_yaml
    caddyfile         = local.caddyfile
    deploy_script = templatefile("${path.module}/templates/deploy.sh.tftpl", {
      stack_dir    = local.stack_dir
      region       = var.aws_region
      ecr_registry = local.ecr_registry
    })
  })

  # Replace the instance only when the bootstrap script or the AMI changes, not
  # on every plan: user_data changes must not silently recreate the box.
  user_data_replace_on_change = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 2
  }

  tags = { Name = "${local.name}-app" }
}

resource "aws_volume_attachment" "data" {
  device_name = local.data_device
  volume_id   = aws_ebs_volume.data.id
  instance_id = aws_instance.app.id
}

resource "aws_eip" "app" {
  domain   = "vpc"
  instance = aws_instance.app.id

  tags = { Name = "${local.name}-eip" }
}

###############################################################################
# Alarms
###############################################################################

resource "aws_sns_topic" "alerts" {
  count = var.alert_email == "" ? 0 : 1
  name  = "${local.name}-alerts"
}

resource "aws_sns_topic_subscription" "alerts" {
  count = var.alert_email == "" ? 0 : 1

  topic_arn = aws_sns_topic.alerts[0].arn
  protocol  = "email"
  endpoint  = var.alert_email
}

locals {
  alert_topic_arns = aws_sns_topic.alerts[*].arn
}

resource "aws_cloudwatch_metric_alarm" "instance_status" {
  alarm_name          = "${local.name}-instance-status"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 2
  metric_name         = "StatusCheckFailed"
  namespace           = "AWS/EC2"
  period              = 300
  statistic           = "Maximum"
  threshold           = 0
  alarm_description   = "The OpsBridge instance is failing its EC2 status checks"
  treat_missing_data  = "breaching"

  dimensions = { InstanceId = aws_instance.app.id }

  alarm_actions = local.alert_topic_arns
}

resource "aws_cloudwatch_metric_alarm" "disk_space" {
  alarm_name          = "${local.name}-data-disk"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "disk_used_percent"
  namespace           = "CWAgent"
  period              = 300
  statistic           = "Maximum"
  threshold           = 85
  alarm_description   = "The Postgres data disk is 85% full"
  treat_missing_data  = "notBreaching"

  dimensions = {
    InstanceId = aws_instance.app.id
    path       = "/data"
    fstype     = "ext4"
  }

  alarm_actions = local.alert_topic_arns
}
