#############################################
# Multi-Agent Orchestration — core infrastructure
#############################################

locals {
  name = "${var.project_name}-${var.environment}"
}

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "main" {
  description             = "${local.name} key"
  enable_key_rotation     = true
  deletion_window_in_days = 7
}

# ---------- State + memory ----------
resource "aws_dynamodb_table" "state" {
  name         = "${local.name}-state"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk" # SESSION#<id>
  range_key    = "sk" # TASK#<id> | MEMORY#<agent>

  attribute {
    name = "pk"
    type = "S"
  }
  attribute {
    name = "sk"
    type = "S"
  }
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.main.arn
  }
}

# ---------- Delegation queue + DLQ ----------
resource "aws_sqs_queue" "deleg_dlq" {
  name                      = "${local.name}-deleg-dlq"
  kms_master_key_id         = aws_kms_key.main.id
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "deleg" {
  name                       = "${local.name}-deleg"
  kms_master_key_id          = aws_kms_key.main.id
  visibility_timeout_seconds = 120
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.deleg_dlq.arn
    maxReceiveCount     = 3
  })
}

# ---------- Human approval notifications ----------
resource "aws_sns_topic" "approvals" {
  name              = "${local.name}-approvals"
  kms_master_key_id = aws_kms_key.main.id
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.approval_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.approvals.arn
  protocol  = "email"
  endpoint  = var.approval_email
}

# ---------- Step Functions (deterministic workflow + HITL) ----------
resource "aws_iam_role" "sfn" {
  name = "${local.name}-sfn-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "states.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "sfn" {
  name = "${local.name}-sfn-policy"
  role = aws_iam_role.sfn.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.deleg.arn },
      { Effect = "Allow", Action = ["sns:Publish"], Resource = aws_sns_topic.approvals.arn },
      { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:GetItem"], Resource = aws_dynamodb_table.state.arn },
      { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = "*" },
      { Effect = "Allow", Action = ["logs:CreateLogDelivery", "logs:GetLogDelivery", "logs:UpdateLogDelivery", "logs:DeleteLogDelivery", "logs:ListLogDeliveries", "logs:PutResourcePolicy", "logs:DescribeResourcePolicies", "logs:DescribeLogGroups"], Resource = "*" }
    ]
  })
}

resource "aws_sfn_state_machine" "orchestrator" {
  name     = "${local.name}-orchestrator"
  role_arn = aws_iam_role.sfn.arn
  type     = "STANDARD"
  definition = jsonencode({
    Comment = "Supervisor orchestration with parallel specialists and HITL approval"
    StartAt = "Plan"
    States = {
      Plan = {
        Type     = "Pass"
        Next     = "FanOut"
        Result   = { planned = true }
        ResultPath = "$.plan"
      }
      FanOut = {
        Type = "Parallel"
        Next = "Approval"
        Branches = [
          { StartAt = "Research", States = { Research = { Type = "Pass", End = true } } },
          { StartAt = "Analyze", States = { Analyze = { Type = "Pass", End = true } } },
          { StartAt = "Comply", States = { Comply = { Type = "Pass", End = true } } }
        ]
      }
      Approval = {
        Type     = "Task"
        Resource = "arn:aws:states:::sns:publish.waitForTaskToken"
        Parameters = {
          TopicArn = aws_sns_topic.approvals.arn
          Message = {
            "taskToken.$" = "$$.Task.Token"
            action        = "approve-report"
          }
        }
        Next = "Report"
      }
      Report = {
        Type = "Pass"
        End  = true
      }
    }
  })
  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.sfn.arn}:*"
    include_execution_data = true
    level                  = "ALL"
  }
}

# ---------- Agent role (AgentCore + specialists) ----------
resource "aws_iam_role" "agent" {
  name = "${local.name}-agent-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = ["bedrock.amazonaws.com", "lambda.amazonaws.com"] }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "agent" {
  name = "${local.name}-agent-policy"
  role = aws_iam_role.agent.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"], Resource = "*" },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem", "dynamodb:UpdateItem"], Resource = aws_dynamodb_table.state.arn },
      { Effect = "Allow", Action = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], Resource = aws_sqs_queue.deleg.arn },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = aws_kms_key.main.arn }
    ]
  })
}

resource "aws_cloudwatch_log_group" "sfn" {
  name              = "/pinpole/${local.name}/sfn"
  retention_in_days = var.log_retention_days
}

resource "aws_cloudwatch_log_group" "agents" {
  name              = "/pinpole/${local.name}/agents"
  retention_in_days = var.log_retention_days
}

# AGENTCORE: Supervisor + specialist runtimes and AgentCore Memory are
# created via the AgentCore starter toolkit / CDK using aws_iam_role.agent
# and aws_dynamodb_table.state. Hook documents the handoff.
resource "null_resource" "agentcore" {
  triggers = {
    role  = aws_iam_role.agent.arn
    state = aws_dynamodb_table.state.arn
    queue = aws_sqs_queue.deleg.arn
  }
}
