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
  default_tags {
    tags = {
      Project   = "multi-agent-orchestration"
      ManagedBy = "terraform"
      Owner     = "nitmonk"
      Stack     = var.project_name
    }
  }
}
