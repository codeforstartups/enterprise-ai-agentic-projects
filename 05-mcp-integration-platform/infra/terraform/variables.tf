variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "project_name" {
  type    = string
  default = "pinpole-mcp"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "salesforce_oauth_client_id" {
  description = "Salesforce connected-app client id (stored in Secrets Manager)"
  type        = string
  default     = "REPLACE_ME"
  sensitive   = true
}

variable "log_retention_days" {
  type    = number
  default = 90
}
