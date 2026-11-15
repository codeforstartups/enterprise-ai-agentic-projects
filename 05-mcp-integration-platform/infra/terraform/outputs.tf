output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.main.id
}

output "oidc_discovery_url" {
  value = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.main.id}/.well-known/openid-configuration"
}

output "salesforce_secret_arn" {
  value = aws_secretsmanager_secret.salesforce.arn
}

output "audit_table" {
  value = aws_dynamodb_table.audit.name
}

output "gateway_role_arn" {
  value = aws_iam_role.gateway.arn
}

output "pinpole_registration" {
  value = jsonencode({
    project   = "mcp-integration-platform"
    stack     = local.name
    region    = var.region
    log_group = aws_cloudwatch_log_group.app.name
    resources = {
      cognito_pool      = aws_cognito_user_pool.main.arn
      salesforce_secret = aws_secretsmanager_secret.salesforce.arn
      audit_table       = aws_dynamodb_table.audit.arn
      gateway_role      = aws_iam_role.gateway.arn
    }
  })
}
