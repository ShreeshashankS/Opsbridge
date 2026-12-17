variable "aws_region" {
  description = "AWS region to deploy into"
  type        = string
  default     = "us-east-1"
}

variable "project" {
  description = "Project name, used as a resource name prefix"
  type        = string
  default     = "opsbridge"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be either staging or production"
  }
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.42.0.0/16"
}

# --- Database ---------------------------------------------------------------

variable "db_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t4g.micro"
}

variable "db_name" {
  description = "Name of the application database"
  type        = string
  default     = "opsbridge"
}

variable "db_username" {
  description = "Master username for RDS"
  type        = string
  default     = "opsbridge"
}

# --- Cache ------------------------------------------------------------------

variable "redis_node_type" {
  description = "ElastiCache node type"
  type        = string
  default     = "cache.t4g.micro"
}

# --- Containers -------------------------------------------------------------

variable "api_image" {
  description = "Full image reference for the API, e.g. ghcr.io/org/opsbridge/api:sha"
  type        = string
  default     = "ghcr.io/example/opsbridge/api:latest"
}

variable "worker_image" {
  description = "Full image reference for the worker"
  type        = string
  default     = "ghcr.io/example/opsbridge/worker:latest"
}

variable "api_cpu" {
  description = "Fargate CPU units for the API task"
  type        = number
  default     = 512
}

variable "api_memory" {
  description = "Fargate memory (MiB) for the API task"
  type        = number
  default     = 1024
}

variable "worker_cpu" {
  description = "Fargate CPU units for the worker task"
  type        = number
  default     = 512
}

variable "worker_memory" {
  description = "Fargate memory (MiB) for the worker task"
  type        = number
  default     = 1024
}

variable "api_desired_count" {
  description = "Number of API tasks"
  type        = number
  default     = 1
}

variable "worker_desired_count" {
  description = "Number of worker tasks"
  type        = number
  default     = 1
}

variable "cors_origins" {
  description = "Comma-separated origins allowed to call the API"
  type        = string
  default     = "http://localhost:5173"
}

variable "certificate_arn" {
  description = "ACM certificate ARN for the HTTPS listener. Leave empty to provision HTTP redirect only."
  type        = string
  default     = ""
}

variable "alert_email" {
  description = "Email address subscribed to CloudWatch alarms. Leave empty to skip alerts."
  type        = string
  default     = ""
}
