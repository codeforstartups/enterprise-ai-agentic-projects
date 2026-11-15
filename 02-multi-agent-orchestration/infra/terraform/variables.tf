variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "project_name" {
  type    = string
  default = "pinpole-agents"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "model_id" {
  type    = string
  default = "anthropic.claude-3-5-sonnet-20241022-v2:0"
}

variable "approval_email" {
  description = "Email to receive human-in-the-loop approval notifications"
  type        = string
  default     = ""
}

variable "log_retention_days" {
  type    = number
  default = 30
}
