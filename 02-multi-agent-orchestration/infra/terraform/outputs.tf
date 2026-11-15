output "state_table" {
  value = aws_dynamodb_table.state.name
}

output "delegation_queue_url" {
  value = aws_sqs_queue.deleg.url
}

output "state_machine_arn" {
  value = aws_sfn_state_machine.orchestrator.arn
}

output "approvals_topic_arn" {
  value = aws_sns_topic.approvals.arn
}

output "agent_role_arn" {
  value = aws_iam_role.agent.arn
}

output "pinpole_registration" {
  value = jsonencode({
    project   = "multi-agent-orchestration"
    stack     = local.name
    region    = var.region
    log_group = aws_cloudwatch_log_group.agents.name
    resources = {
      state_table   = aws_dynamodb_table.state.arn
      state_machine = aws_sfn_state_machine.orchestrator.arn
      delegation    = aws_sqs_queue.deleg.arn
      approvals     = aws_sns_topic.approvals.arn
      agent_role    = aws_iam_role.agent.arn
    }
  })
}
