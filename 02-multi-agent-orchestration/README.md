# Project 02 — Multi-Agent Enterprise Orchestration

A supervisor-driven system with specialized **Research, Analyst, Compliance and Reporting** agents that together answer complex, cross-department questions and produce an executive report.

## What this project teaches
- Supervisor vs hierarchical orchestration; sequential vs parallel execution
- Shared vs isolated memory; delegation & handoff contracts
- Structured outputs + schema validation
- Retry, timeout, compensation and **human-in-the-loop** approval gates
- When to use **agents** (dynamic reasoning) vs **Step Functions** (auditable workflow)

## AWS service selection

| Concern | Service |
|---------|---------|
| Agent hosting | Bedrock AgentCore Runtime |
| Persistent agent context | AgentCore Memory |
| Deterministic orchestration | AWS Step Functions |
| Async delegation | SQS |
| Task / workflow state | DynamoDB |
| Model inference | Amazon Bedrock (Claude) |
| Approvals | Step Functions `waitForTaskToken` + SNS/email |
| Traces | AgentCore Observability + CloudWatch |

## Contents
- [`diagrams/c4-model.md`](diagrams/c4-model.md)
- [`diagrams/sequence-diagrams.md`](diagrams/sequence-diagrams.md)
- [`diagrams/solution-architecture.md`](diagrams/solution-architecture.md)
- [`infra/terraform/`](infra/terraform/)

See the root [README](../README.md) for rendering + deploy instructions.
