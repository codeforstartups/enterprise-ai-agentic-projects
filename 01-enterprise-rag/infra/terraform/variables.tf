variable "region" {
  description = "AWS region"
  type        = string
  default     = "ap-south-1"
}

variable "project_name" {
  description = "Stack name prefix (lowercase, hyphens)"
  type        = string
  default     = "pinpole-rag"
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  default     = "dev"
}

variable "embedding_model_id" {
  description = "Bedrock embedding model id"
  type        = string
  default     = "amazon.titan-embed-text-v2:0"
}

variable "generation_model_id" {
  description = "Bedrock generation model id (Claude). Use an inference-profile id (us./apac. prefix) where on-demand is unsupported."
  type        = string
  default     = "apac.anthropic.claude-sonnet-4-5-20250929-v1:0"
}

variable "reranking_model_id" {
  description = "Bedrock reranking model id used by the retriever. Verify availability in your region with `aws bedrock list-foundation-models`."
  type        = string
  default     = "amazon.rerank-v1:0"
}

variable "embedding_dimensions" {
  description = "Vector dimension produced by the embedding model (Titan Embed Text v2 supports 1024 / 512 / 256)."
  type        = number
  default     = 1024
}

variable "chunking_strategy" {
  description = "KB chunking strategy: FIXED_SIZE | SEMANTIC | HIERARCHICAL | NONE. IRREVERSIBLE after data-source creation."
  type        = string
  default     = "HIERARCHICAL"
  validation {
    condition     = contains(["FIXED_SIZE", "SEMANTIC", "HIERARCHICAL", "NONE"], var.chunking_strategy)
    error_message = "chunking_strategy must be one of FIXED_SIZE, SEMANTIC, HIERARCHICAL, NONE."
  }
}

variable "fixed_chunk_max_tokens" {
  description = "Max tokens per chunk for FIXED_SIZE chunking."
  type        = number
  default     = 300
}

variable "fixed_chunk_overlap_percentage" {
  description = "Overlap percentage for FIXED_SIZE chunking (10-20% recommended)."
  type        = number
  default     = 15
}

variable "enable_advanced_parsing" {
  description = "Use a foundation model to parse documents (recommended when PDFs contain tables/figures). Adds parsing cost."
  type        = bool
  default     = true
}

variable "parsing_model_id" {
  description = "Foundation-model id used for advanced (FM-based) PDF parsing. Must be a multimodal FM id (not an inference profile)."
  type        = string
  default     = "anthropic.claude-3-5-sonnet-20241022-v2:0"
}

variable "vector_index_name" {
  description = "OpenSearch Serverless vector index name backing the Knowledge Base."
  type        = string
  default     = "enterprise-rag-index"
}

variable "s3_inclusion_prefixes" {
  description = "S3 key prefixes the KB data source ingests (tenant/department scoped)."
  type        = list(string)
  default     = ["tenants/"]
}

variable "cognito_callback_urls" {
  description = "Allowed OAuth callback URLs for the SPA client"
  type        = list(string)
  default     = ["http://localhost:3000/api/auth/callback"]
}

variable "deploy_agent" {
  description = "When true, Terraform builds the ARM64 agent image and registers the AgentCore runtime via a deploy hook (needs Docker + the AgentCore CLI). Leave false to provision infra only."
  type        = bool
  default     = false
}

variable "log_retention_days" {
  description = "CloudWatch log retention"
  type        = number
  default     = 30
}
