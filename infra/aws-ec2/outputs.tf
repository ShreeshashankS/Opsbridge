output "public_ip" {
  description = "Elastic IP — point the DNS record for var.domain at this address"
  value       = aws_eip.app.public_ip
}

output "url" {
  description = "Application URL"
  value       = var.domain == "localhost" ? "https://${aws_eip.app.public_ip}" : "https://${var.domain}"
}

output "instance_id" {
  description = "Instance id, for `aws ssm start-session --target <id>`"
  value       = aws_instance.app.id
}

output "ssm_start_session" {
  description = "Ready-to-run shell command to open a session on the box"
  value       = "aws ssm start-session --target ${aws_instance.app.id} --region ${var.aws_region}"
}

output "ecr_repositories" {
  description = "Repository URIs the CI workflow pushes to"
  value = {
    api    = aws_ecr_repository.api.repository_url
    worker = aws_ecr_repository.worker.repository_url
    web    = aws_ecr_repository.web.repository_url
  }
}

output "storage_bucket" {
  description = "S3 bucket holding ticket attachments and the model artifact"
  value       = aws_s3_bucket.storage.bucket
}

output "data_volume_id" {
  description = "EBS volume holding Postgres data — snapshot this before any risky change"
  value       = aws_ebs_volume.data.id
}

output "log_group" {
  description = "CloudWatch log group receiving container logs"
  value       = aws_cloudwatch_log_group.app.name
}

output "ssm_parameters" {
  description = "SSM parameter names holding the generated secrets"
  value = [
    aws_ssm_parameter.db_password.name,
    aws_ssm_parameter.secret_key.name,
    aws_ssm_parameter.webhook_secret.name,
  ]
}
