variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "project_name" {
  type    = string
  default = "pinpole-securechat"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "groups" {
  description = "RBAC groups to create in Cognito"
  type        = list(string)
  default     = ["FinanceAnalyst", "HRAdmin", "Engineering", "Admin"]
}

variable "cognito_callback_urls" {
  type    = list(string)
  default = ["http://localhost:3000/api/auth/callback"]
}

variable "log_retention_days" {
  type    = number
  default = 90
}
