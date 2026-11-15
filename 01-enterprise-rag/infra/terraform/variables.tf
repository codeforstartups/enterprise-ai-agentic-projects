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
  description = "Bedrock generation model id (Claude)"
  type        = string
  default     = "anthropic.claude-3-5-sonnet-20241022-v2:0"
}

variable "cognito_callback_urls" {
  description = "Allowed OAuth callback URLs for the SPA client"
  type        = list(string)
  default     = ["http://localhost:3000/api/auth/callback"]
}

variable "log_retention_days" {
  description = "CloudWatch log retention"
  type        = number
  default     = 30
}
