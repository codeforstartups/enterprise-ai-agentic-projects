#############################################
# Minimal, zero-cost Terraform smoke test
# Creates ONE encrypted S3 bucket. Nothing billable while idle.
# Destroy it anytime with: terraform destroy
#############################################

terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.60.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

data "aws_caller_identity" "me" {}

resource "aws_s3_bucket" "demo" {
  bucket = "nitmonk-tf-hello-${data.aws_caller_identity.me.account_id}"
}

resource "aws_s3_bucket_server_side_encryption_configuration" "demo" {
  bucket = aws_s3_bucket.demo.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256" # SSE-S3, no KMS cost
    }
  }
}

resource "aws_s3_bucket_public_access_block" "demo" {
  bucket                  = aws_s3_bucket.demo.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "bucket_name" {
  value = aws_s3_bucket.demo.id
}

output "account_id" {
  value = data.aws_caller_identity.me.account_id
}

output "region" {
  value = var.region
}
