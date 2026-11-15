#############################################
# Document Intelligence — core infrastructure
#############################################

locals {
  name = "${var.project_name}-${var.environment}"
}

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "main" {
  description         = "${local.name} key"
  enable_key_rotation = true
}

# ---------- S3 landing + archive ----------
resource "aws_s3_bucket" "landing" {
  bucket = "${local.name}-landing-${data.aws_caller_identity.current.account_id}"
}

resource "aws_s3_bucket_server_side_encryption_configuration" "landing" {
  bucket = aws_s3_bucket.landing.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.main.arn
    }
  }
}

resource "aws_s3_bucket_public_access_block" "landing" {
  bucket                  = aws_s3_bucket.landing.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_notification" "landing" {
  bucket      = aws_s3_bucket.landing.id
  eventbridge = true
}

# ---------- Ingestion queue + DLQ ----------
resource "aws_sqs_queue" "dlq" {
  name                      = "${local.name}-dlq"
  kms_master_key_id         = aws_kms_key.main.id
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "ingest" {
  name                       = "${local.name}-ingest"
  kms_master_key_id          = aws_kms_key.main.id
  visibility_timeout_seconds = 900
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 5
  })
}

resource "aws_cloudwatch_event_rule" "created" {
  name = "${local.name}-created"
  event_pattern = jsonencode({
    source      = ["aws.s3"]
    detail-type = ["Object Created"]
    detail      = { bucket = { name = [aws_s3_bucket.landing.id] } }
  })
}

resource "aws_cloudwatch_event_target" "to_sqs" {
  rule = aws_cloudwatch_event_rule.created.name
  arn  = aws_sqs_queue.ingest.arn
}

resource "aws_sqs_queue_policy" "evb" {
  queue_url = aws_sqs_queue.ingest.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.ingest.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.created.arn } }
    }]
  })
}

# ---------- Jobs / versions / lineage ----------
resource "aws_dynamodb_table" "jobs" {
  name         = "${local.name}-jobs"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "doc_id"
  range_key    = "version"

  attribute {
    name = "doc_id"
    type = "S"
  }
  attribute {
    name = "version"
    type = "N"
  }
  attribute {
    name = "content_hash"
    type = "S"
  }
  global_secondary_index {
    name            = "by_content_hash"
    hash_key        = "content_hash"
    projection_type = "KEYS_ONLY"
  }
  server_side_encryption {
    enabled     = true
    kms_key_arn = aws_kms_key.main.arn
  }
  point_in_time_recovery {
    enabled = true
  }
}

# ---------- OpenSearch Serverless index ----------
resource "aws_opensearchserverless_security_policy" "enc" {
  name = "${local.name}-enc"
  type = "encryption"
  policy = jsonencode({
    Rules       = [{ Resource = ["collection/${local.name}"], ResourceType = "collection" }]
    AWSOwnedKey = true
  })
}

resource "aws_opensearchserverless_security_policy" "net" {
  name = "${local.name}-net"
  type = "network"
  policy = jsonencode([{
    Rules           = [{ Resource = ["collection/${local.name}"], ResourceType = "collection" }]
    AllowFromPublic = true
  }])
}

resource "aws_opensearchserverless_collection" "idx" {
  name       = local.name
  type       = "VECTORSEARCH"
  depends_on = [aws_opensearchserverless_security_policy.enc, aws_opensearchserverless_security_policy.net]
}

# ---------- Worker role ----------
resource "aws_iam_role" "worker" {
  name = "${local.name}-worker-role"
  assume_role_policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Principal = { Service = "lambda.amazonaws.com" }, Action = "sts:AssumeRole" }]
  })
}

resource "aws_iam_role_policy" "worker" {
  name = "${local.name}-worker-policy"
  role = aws_iam_role.worker.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["s3:GetObject"], Resource = "${aws_s3_bucket.landing.arn}/*" },
      { Effect = "Allow", Action = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], Resource = aws_sqs_queue.ingest.arn },
      { Effect = "Allow", Action = ["textract:AnalyzeDocument", "textract:DetectDocumentText", "textract:StartDocumentAnalysis", "textract:GetDocumentAnalysis"], Resource = "*" },
      { Effect = "Allow", Action = ["bedrock:InvokeModel"], Resource = "*" },
      { Effect = "Allow", Action = ["comprehend:DetectEntities", "comprehend:ClassifyDocument"], Resource = "*" },
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"], Resource = [aws_dynamodb_table.jobs.arn, "${aws_dynamodb_table.jobs.arn}/index/*"] },
      { Effect = "Allow", Action = ["aoss:APIAccessAll"], Resource = aws_opensearchserverless_collection.idx.arn },
      { Effect = "Allow", Action = ["kms:Decrypt", "kms:GenerateDataKey"], Resource = aws_kms_key.main.arn }
    ]
  })
}

resource "aws_opensearchserverless_access_policy" "data" {
  name = "${local.name}-data"
  type = "data"
  policy = jsonencode([{
    Rules = [
      { Resource = ["collection/${local.name}"], Permission = ["aoss:*"], ResourceType = "collection" },
      { Resource = ["index/${local.name}/*"], Permission = ["aoss:*"], ResourceType = "index" }
    ]
    Principal = [aws_iam_role.worker.arn]
  }])
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/pinpole/${local.name}"
  retention_in_days = var.log_retention_days
}

# CloudWatch alarm on DLQ depth (operational signal for Pinpole)
resource "aws_cloudwatch_metric_alarm" "dlq_depth" {
  alarm_name          = "${local.name}-dlq-not-empty"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  dimensions          = { QueueName = aws_sqs_queue.dlq.name }
}

# AGENTCORE / A2I: human-review flow definition is created via the console or
# CLI and referenced by the worker. Hook documents the handoff.
resource "null_resource" "a2i_flow" {
  triggers = { threshold = tostring(var.confidence_threshold) }
}
