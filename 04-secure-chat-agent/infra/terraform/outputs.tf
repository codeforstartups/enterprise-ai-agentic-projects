output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.main.id
}

output "cognito_spa_client_id" {
  value = aws_cognito_user_pool_client.spa.id
}

output "oidc_discovery_url" {
  description = "Use as discoveryUrl in the AgentCore JWT authorizer"
  value       = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.main.id}/.well-known/openid-configuration"
}

output "policy_store_id" {
  value = aws_verifiedpermissions_policy_store.main.policy_store_id
}

output "acl_table" {
  value = aws_dynamodb_table.acl.name
}

output "conversations_table" {
  value = aws_dynamodb_table.conversations.name
}

output "pinpole_registration" {
  value = jsonencode({
    project   = "secure-chat-agent"
    stack     = local.name
    region    = var.region
    log_group = aws_cloudwatch_log_group.app.name
    resources = {
      cognito_pool  = aws_cognito_user_pool.main.arn
      policy_store  = aws_verifiedpermissions_policy_store.main.arn
      acl_table     = aws_dynamodb_table.acl.arn
      conversations = aws_dynamodb_table.conversations.arn
      agent_role    = aws_iam_role.agent.arn
    }
  })
}
