# Sequence Diagrams — MCP Integration Platform

## 1. Inbound vs outbound auth (per-user Salesforce)

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant GW as AgentCore Gateway (inbound JWT)
  participant ID as AgentCore Identity
  participant SM as Secrets Manager
  participant SF as Salesforce
  U->>GW: Request + JWT (inbound auth)
  GW->>ID: Need Salesforce token for this user
  ID->>SM: Fetch/refresh user OAuth grant
  SM-->>ID: User-scoped token
  ID-->>GW: Delegated token (as the user)
  GW->>SF: Query opportunities (user's own visibility)
  SF-->>GW: Records
  GW-->>U: Results (scoped to the user)
```

## 2. Write with idempotency + approval

```mermaid
sequenceDiagram
  autonumber
  participant Ag as Agent
  participant GW as Gateway
  participant DD as DynamoDB (idempotency)
  participant H as Human
  participant SF as Salesforce
  Ag->>GW: UpdateOpportunity (idempotency-key)
  GW->>DD: Seen key before?
  alt Duplicate
    DD-->>GW: Return prior result (no-op)
  else New mutation
    GW->>H: Approve write?
    H-->>GW: Approved
    GW->>SF: Update (idempotent)
    GW->>DD: Store key + result + audit
  end
  GW-->>Ag: Done
```

## 3. Multi-provider task with fallback

```mermaid
sequenceDiagram
  autonumber
  participant Ag as Agent
  participant GW as Gateway
  participant SF as Salesforce MCP
  participant SN as ServiceNow MCP
  participant SL as Slack MCP
  Ag->>GW: "Stale opps + related tickets → draft email"
  GW->>SF: Find opps (no update 14d)
  SF-->>GW: Opportunity list
  GW->>SN: Summarize related tickets
  alt ServiceNow unavailable
    SN-->>GW: 5xx
    GW->>GW: Fallback: note "tickets unavailable", continue
  else OK
    SN-->>GW: Ticket summaries
  end
  GW->>SL: Draft follow-up (no send w/o approval)
  SL-->>Ag: Draft ready
```
