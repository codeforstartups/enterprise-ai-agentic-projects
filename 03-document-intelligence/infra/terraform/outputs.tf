output "landing_bucket" {
  value = aws_s3_bucket.landing.id
}

output "ingest_queue_url" {
  value = aws_sqs_queue.ingest.url
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "jobs_table" {
  value = aws_dynamodb_table.jobs.name
}

output "index_endpoint" {
  value = aws_opensearchserverless_collection.idx.collection_endpoint
}

output "pinpole_registration" {
  value = jsonencode({
    project   = "document-intelligence"
    stack     = local.name
    region    = var.region
    log_group = aws_cloudwatch_log_group.app.name
    resources = {
      landing_bucket = aws_s3_bucket.landing.arn
      ingest_queue   = aws_sqs_queue.ingest.arn
      dlq            = aws_sqs_queue.dlq.arn
      jobs_table     = aws_dynamodb_table.jobs.arn
      index          = aws_opensearchserverless_collection.idx.arn
      worker_role    = aws_iam_role.worker.arn
    }
  })
}
