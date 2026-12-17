output "api_url" {
  description = "Public DNS name of the load balancer"
  value       = "http://${aws_lb.api.dns_name}"
}

output "ecs_cluster_name" {
  description = "ECS cluster name, for `aws ecs` commands and runbooks"
  value       = aws_ecs_cluster.main.name
}

output "api_service_name" {
  description = "ECS service name for the API"
  value       = aws_ecs_service.api.name
}

output "worker_service_name" {
  description = "ECS service name for the worker"
  value       = aws_ecs_service.worker.name
}

output "database_endpoint" {
  description = "RDS endpoint host:port"
  value       = aws_db_instance.postgres.endpoint
  sensitive   = true
}

output "redis_endpoint" {
  description = "ElastiCache endpoint"
  value       = aws_elasticache_cluster.redis.cache_nodes[0].address
}

output "attachments_bucket" {
  description = "S3 bucket for ticket attachments"
  value       = aws_s3_bucket.attachments.bucket
}

output "log_groups" {
  description = "CloudWatch log groups to open in the console"
  value = {
    api    = aws_cloudwatch_log_group.api.name
    worker = aws_cloudwatch_log_group.worker.name
  }
}

output "secret_parameter_names" {
  description = "SSM parameters holding generated secrets (values are not exported)"
  value = [
    aws_ssm_parameter.database_url.name,
    aws_ssm_parameter.secret_key.name,
    aws_ssm_parameter.webhook_secret.name,
  ]
}
