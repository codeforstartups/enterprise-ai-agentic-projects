variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "project_name" {
  type    = string
  default = "pinpole-docintel"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "confidence_threshold" {
  description = "Below this score, route extraction to A2I human review"
  type        = number
  default     = 0.85
}

variable "log_retention_days" {
  type    = number
  default = 30
}
