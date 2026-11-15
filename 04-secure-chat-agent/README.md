# Project 04 — Secure Enterprise Chat Agent (RBAC + ABAC + ACL)

The flagship. A conversational agent for 10,000 employees that **never discloses data the authenticated user is not authorized to access** — enforced outside the LLM.

## What this project teaches
- Cognito OAuth2 + JWT; API Gateway + AgentCore JWT authorizer
- **RBAC** (roles), **ABAC** (department/region/classification/tenant), **document ACL**
- Row & tenant isolation; conversation/memory filtering
- Prompt-injection & data-leakage protection
- **The critical lesson:** JWT validation ≠ document authorization; authorization happens outside the LLM

## Authorization model

| Mechanism | Example | Responsibility |
|-----------|---------|----------------|
| RBAC | `FinanceAnalyst` | Role permissions |
| ABAC | `department=Finance` | Attribute restrictions |
| Tenant | `tenant-001` | Org boundary |
| ACL | `doc-123 → UserA` | Resource permission |
| Scope | `enterprise/read` | API-level permission |

Enforcement points: API middleware · retrieval service · agent tool router · MCP gateway · conversation memory. Engine: **Amazon Verified Permissions (Cedar)** or a dedicated policy service.

## Contents
- [`diagrams/c4-model.md`](diagrams/c4-model.md)
- [`diagrams/sequence-diagrams.md`](diagrams/sequence-diagrams.md)
- [`diagrams/solution-architecture.md`](diagrams/solution-architecture.md)
- [`infra/terraform/`](infra/terraform/) — Cognito (groups, scopes, custom attrs), Verified Permissions policy store, DynamoDB (ACL + conversations), OpenSearch, IAM, KMS

See the root [README](../README.md) for rendering + deploy instructions.
