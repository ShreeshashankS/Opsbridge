variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "production"

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production"
  }
}

variable "vpc_cidr" {
  description = "CIDR for the VPC"
  type        = string
  default     = "10.43.0.0/16"
}

variable "availability_zone" {
  description = "AZ to place the instance and its EBS volume in. Empty picks the first available."
  type        = string
  default     = ""
}

variable "instance_type" {
  description = "EC2 instance type. t3.small holds the full stack for a demo; t3.medium is a safer default with Postgres."
  type        = string
  default     = "t3.medium"
}

variable "root_volume_size_gb" {
  description = "Root EBS volume size in GB (OS, Docker images)"
  type        = number
  default     = 30
}

variable "data_volume_size_gb" {
  description = "Dedicated EBS volume for Postgres data, in GB"
  type        = number
  default     = 30
}

variable "image_tag" {
  description = "Image tag to deploy, normally the commit SHA pushed by CI"
  type        = string
  default     = "latest"
}

variable "domain" {
  description = <<-EOT
    Public DNS name pointed at the Elastic IP. Caddy obtains a Let's Encrypt
    certificate for it. Leave as localhost for a smoke test with a self-signed
    certificate.
  EOT
  type        = string
  default     = "localhost"
}

variable "acme_email" {
  description = "Contact address for ACME certificate registration"
  type        = string
  default     = ""
}

variable "db_user" {
  description = "Postgres superuser created inside the container"
  type        = string
  default     = "opsbridge"
}

variable "db_name" {
  description = "Application database name"
  type        = string
  default     = "opsbridge"
}

variable "log_retention_days" {
  description = "CloudWatch log retention"
  type        = number
  default     = 30
}

variable "alert_email" {
  description = "Email subscribed to alarms. Empty disables alerting."
  type        = string
  default     = ""
}
