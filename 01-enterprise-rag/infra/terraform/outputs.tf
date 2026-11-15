output "documents_bucket" {
  description = "S3 bucket for raw documents"
  value       = aws_s3_bucket.docs.id
}

output "metadata_table" {
  value = aws_dynamodb_table.metadata.name
}

output "vector_collection_endpoint" {
  value = aws_opensearchserverless_collection.vectors.collection_endpoint
}

output "cognito_user_pool_id" {
  value = aws_cognito_user_pool.main.id
}

output "cognito_spa_client_id" {
  value = aws_cognito_user_pool_client.spa.id
}

output "agent_role_arn" {
  value = aws_iam_role.agent.arn
}

# Register this stack on your Pinpole dashboard
output "pinpole_registration" {
  description = "Metadata to register the deployed stack on Pinpole"
  value = jsonencode({
    project    = "enterprise-rag"
    stack      = local.name
    region     = var.region
    log_group  = aws_cloudwatch_log_group.app.name
    resources = {
      s3_documents = aws_s3_bucket.docs.arn
      dynamodb     = aws_dynamodb_table.metadata.arn
      opensearch   = aws_opensearchserverless_collection.vectors.arn
      cognito_pool = aws_cognito_user_pool.main.arn
      agent_role   = aws_iam_role.agent.arn
    }
  })
}
