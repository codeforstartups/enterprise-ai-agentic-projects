#############################################
# AgentCore Runtime — execution role, ECR repo, deploy hook
#
# Bedrock AgentCore Runtime is created on the bedrock-agentcore-control API and
# has no stable first-class Terraform resource. Terraform provisions everything
# the runtime needs (IAM execution role, ARM64 image registry, log group) and a
# deploy hook builds + registers the runtime via the AgentCore CLI. The agent
# container source is in ../../agent.
#############################################

# ---------- ECR: ARM64 agent image ----------
resource "aws_ecr_repository" "agent" {
  name                 = "${local.name}-agent"
  image_tag_mutability = "MUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.main.arn
  }
}

# ---------- AgentCore Runtime execution role ----------
resource "aws_iam_role" "agentcore" {
  name = "${local.name}-agentcore-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnLike      = { "aws:SourceArn" = "arn:aws:bedrock-agentcore:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:*" }
      }
    }]
  })
}

resource "aws_iam_role_policy" "agentcore" {
  name = "${local.name}-agentcore-policy"
  role = aws_iam_role.agentcore.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "InvokeGenerationAndRerank"
        Effect = "Allow"
        Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:Rerank"]
        # Generation uses an inference profile; rerank + profile routing need broad
        # foundation-model/profile scope. Tighten to specific ARNs in production.
        Resource = [
          "arn:aws:bedrock:*::foundation-model/*",
          "arn:aws:bedrock:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:inference-profile/*",
        ]
      },
      {
        Sid      = "QueryKnowledgeBase"
        Effect   = "Allow"
        Action   = ["bedrock:Retrieve", "bedrock:RetrieveAndGenerate", "bedrock:Rerank"]
        Resource = aws_bedrockagent_knowledge_base.main.arn
      },
      {
        Sid      = "ResolveTenantAcl"
        Effect   = "Allow"
        Action   = ["dynamodb:GetItem", "dynamodb:Query"]
        Resource = [aws_dynamodb_table.metadata.arn, "${aws_dynamodb_table.metadata.arn}/index/*"]
      },
      {
        Sid      = "VectorStoreAccess"
        Effect   = "Allow"
        Action   = ["aoss:APIAccessAll"]
        Resource = aws_opensearchserverless_collection.vectors.arn
      },
      {
        Sid      = "PullAgentImage"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = "*"
      },
      {
        Sid      = "EncryptDecrypt"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = aws_kms_key.main.arn
      },
      {
        Sid      = "Observability"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:CreateLogGroup", "logs:DescribeLogStreams"]
        Resource = ["${aws_cloudwatch_log_group.agentcore.arn}:*", "${aws_cloudwatch_log_group.app.arn}:*"]
      },
      {
        Sid      = "Tracing"
        Effect   = "Allow"
        Action   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords"]
        Resource = "*"
      }
    ]
  })
}

# KMS-encrypted log group for the runtime (per AgentCore security guidance).
resource "aws_cloudwatch_log_group" "agentcore" {
  name              = "/aws/bedrock-agentcore/runtimes/${local.name}-agent"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.main.arn
}

# ---------- Deploy hook ----------
# Builds the ARM64 image, pushes to ECR, and registers/updates the AgentCore
# runtime via scripts/deploy_agentcore.sh. Disabled by default (deploy_agent=false)
# so `terraform apply` provisions infra without requiring Docker + the AgentCore CLI.
resource "null_resource" "agentcore_runtime" {
  count = var.deploy_agent ? 1 : 0

  triggers = {
    role_arn      = aws_iam_role.agentcore.arn
    ecr_repo      = aws_ecr_repository.agent.repository_url
    kb_id         = aws_bedrockagent_knowledge_base.main.id
    agent_src_sha = filesha256("${path.module}/../../agent/rag.py")
    app_src_sha   = filesha256("${path.module}/../../agent/app.py")
  }

  provisioner "local-exec" {
    command = "${path.module}/scripts/deploy_agentcore.sh"
    environment = {
      AWS_REGION          = data.aws_region.current.name
      ECR_REPO_URL        = aws_ecr_repository.agent.repository_url
      AGENT_NAME          = "${local.name}-agent"
      EXECUTION_ROLE_ARN  = aws_iam_role.agentcore.arn
      KNOWLEDGE_BASE_ID   = aws_bedrockagent_knowledge_base.main.id
      GENERATION_MODEL_ID = var.generation_model_id
      RERANK_MODEL_ID     = var.reranking_model_id
      METADATA_TABLE      = aws_dynamodb_table.metadata.name
      AGENT_SRC_DIR       = abspath("${path.module}/../../agent")
    }
  }

  depends_on = [
    aws_iam_role_policy.agentcore,
    aws_bedrockagent_data_source.s3,
  ]
}
