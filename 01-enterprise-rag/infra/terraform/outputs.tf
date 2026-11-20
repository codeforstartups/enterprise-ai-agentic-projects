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

output "knowledge_base_id" {
  description = "Bedrock Knowledge Base id — set as KNOWLEDGE_BASE_ID for the agent"
  value       = aws_bedrockagent_knowledge_base.main.id
}

output "knowledge_base_arn" {
  value = aws_bedrockagent_knowledge_base.main.arn
}

output "data_source_id" {
  description = "KB data source id — needed to start ingestion/sync jobs"
  value       = aws_bedrockagent_data_source.s3.data_source_id
}

output "kb_service_role_arn" {
  value = aws_iam_role.kb.arn
}

output "agentcore_role_arn" {
  description = "AgentCore Runtime execution role"
  value       = aws_iam_role.agentcore.arn
}

output "agent_ecr_repository_url" {
  value = aws_ecr_repository.agent.repository_url
}

output "vector_index_name" {
  value = var.vector_index_name
}

# Convenience block of env values for the agent + ingestion scripts.
output "agent_env" {
  description = "Copy into agent/.env and scripts/.env"
  value = {
    AWS_REGION          = var.region
    KNOWLEDGE_BASE_ID   = aws_bedrockagent_knowledge_base.main.id
    DATA_SOURCE_ID      = aws_bedrockagent_data_source.s3.data_source_id
    DOCUMENTS_BUCKET    = aws_s3_bucket.docs.id
    METADATA_TABLE      = aws_dynamodb_table.metadata.name
    GENERATION_MODEL_ID = var.generation_model_id
    RERANK_MODEL_ID     = var.reranking_model_id
    EMBEDDING_MODEL_ID  = var.embedding_model_id
  }
}

# Register this stack on your Pinpole dashboard
output "pinpole_registration" {
  description = "Metadata to register the deployed stack on Pinpole"
  value = jsonencode({
    project   = "enterprise-rag"
    stack     = local.name
    region    = var.region
    log_group = aws_cloudwatch_log_group.app.name
    resources = {
      s3_documents = aws_s3_bucket.docs.arn
      dynamodb     = aws_dynamodb_table.metadata.arn
      opensearch   = aws_opensearchserverless_collection.vectors.arn
      cognito_pool = aws_cognito_user_pool.main.arn
      agent_role   = aws_iam_role.agent.arn
    }
  })
}
