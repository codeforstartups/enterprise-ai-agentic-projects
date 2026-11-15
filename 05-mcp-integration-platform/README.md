# Project 05 — Enterprise MCP Integration Platform

One AI assistant that acts across CRM, ticketing, comms and internal data via **MCP** — e.g. *"Find high-value Salesforce opportunities with no update in 14 days, summarize related ServiceNow tickets, and draft a follow-up email."*

## What this project teaches
- MCP client/server architecture; multiple MCP servers + tool discovery
- Tools vs resources vs prompts
- **Inbound** auth (who may call the agent) vs **outbound** auth (which systems, on whose behalf)
- Per-user Salesforce access via OAuth delegation (not one shared admin token)
- Idempotency for writes; approval gates; rate limits; audit trail; fallback

## AWS service selection

| Concern | Service |
|---------|---------|
| Inbound auth | Cognito + API Gateway / AgentCore JWT authorizer |
| MCP endpoint + discovery + policy | AgentCore Gateway |
| Outbound credentials | AgentCore Identity (OAuth) + Salesforce credential provider |
| MCP targets | Lambda (Salesforce / ServiceNow / Slack adapters) |
| Secrets | Secrets Manager + KMS |
| Idempotency + audit | DynamoDB |
| Observability | CloudWatch + AgentCore Observability |

## Contents
- [`diagrams/c4-model.md`](diagrams/c4-model.md)
- [`diagrams/sequence-diagrams.md`](diagrams/sequence-diagrams.md)
- [`diagrams/solution-architecture.md`](diagrams/solution-architecture.md)
- [`infra/terraform/`](infra/terraform/)

See the root [README](../README.md) for rendering + deploy instructions.
