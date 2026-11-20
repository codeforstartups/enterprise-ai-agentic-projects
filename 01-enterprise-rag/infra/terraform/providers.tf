terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.60.0"
    }
    null = {
      source  = "hashicorp/null"
      version = ">= 3.2.0"
    }
  }
  # Recommended for teams — uncomment and set a real backend:
  # backend "s3" {
  #   bucket         = "pinpole-tfstate"
  #   key            = "enterprise-rag/terraform.tfstate"
  #   region         = "ap-south-1"
  #   dynamodb_table = "pinpole-tf-locks"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project   = "enterprise-rag"
      ManagedBy = "terraform"
      Owner     = "nitmonk"
      Stack     = var.project_name
    }
  }
}
