output "frontend_url" {
  description = "Open this URL to use the app"
  value       = local.frontend_url
}

output "api_url" {
  description = "Base URL of the HTTP API"
  value       = aws_apigatewayv2_api.http.api_endpoint
}

output "cognito_user_pool_id" {
  description = "Cognito user pool with the travellers' accounts (see Users in the AWS console)"
  value       = aws_cognito_user_pool.users.id
}

output "cognito_client_id" {
  description = "Cognito app client used by the frontend"
  value       = aws_cognito_user_pool_client.web.id
}

output "datalake_bucket" {
  description = "S3 data lake (raw/, curated/, analytics/)"
  value       = aws_s3_bucket.datalake.bucket
}

output "dynamodb_tables" {
  description = "DynamoDB tables of the contract"
  value       = { for k, t in aws_dynamodb_table.this : k => t.name }
}

output "lambda_functions" {
  description = "Lambda function names (see their logs in CloudWatch)"
  value       = { for k, f in aws_lambda_function.fn : k => f.function_name }
}

output "iam_mode" {
  description = "Which IAM approach is deployed"
  value       = var.create_iam_roles ? "least-privilege role per function" : "shared ${var.lab_role_name} (AWS Academy)"
}

output "athena_workgroup" {
  description = "Athena workgroup to query the analytics tables"
  value       = var.enable_analytics ? aws_athena_workgroup.analytics[0].name : null
}
