# C4 Model — Enterprise MCP Integration Platform

## Level 1 — System Context

```mermaid
flowchart TB
  user([Enterprise user]):::person
  sys[["MCP Integration Platform<br/>one agent, many systems"]]:::system
  sf[Salesforce CRM]:::ext
  snow[ServiceNow ITSM]:::ext
  slack[Slack]:::ext
  bedrock[Amazon Bedrock]:::ext

  user -->|natural-language request| sys
  sys -->|per-user OAuth| sf
  sys -->|tickets| snow
  sys -->|messages| slack
  sys -->|reasoning| bedrock

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef system fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:2px;
  classDef ext fill:#f4f6f8,stroke:#8a95a3,color:#16191f,stroke-width:1.2px;
```

## Level 2 — Container

```mermaid
flowchart TB
  user([User]):::person
  cog[Cognito<br/>inbound JWT]:::sec
  ag[Enterprise AI Agent<br/>plan · select · reason]:::agent
  gwy[AgentCore Gateway<br/>MCP endpoint · discovery · policy]:::aws
  idn[AgentCore Identity<br/>outbound OAuth]:::sec
  subgraph mcp[MCP servers · Lambda targets]
    crm[CRM MCP — Salesforce]:::m
    itsm[ITSM MCP — ServiceNow]:::m
    com[Comms MCP — Slack]:::m
  end
  audit[(DynamoDB<br/>idempotency + audit)]:::store
  sm[Secrets Manager]:::sec

  user --> cog --> ag --> gwy
  gwy --> crm
  gwy --> itsm
  gwy --> com
  gwy --> idn --> sm
  gwy --> audit

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef m fill:#fce9f2,stroke:#e7157b,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
```

## Level 3 — Component (MCP tool invocation path)

```mermaid
flowchart TB
  req[/Tool call/]:::io
  disc[Tool discovery + schema validation]:::comp
  pol[Policy check<br/>tool-level permission]:::comp
  idem[Idempotency guard<br/>for writes]:::comp
  appr[Approval gate<br/>for mutations]:::comp
  cred[Credential resolver<br/>per-user OAuth]:::comp
  prov[Provider call + retry/rate-limit]:::comp
  aud[Audit writer]:::comp

  req --> disc --> pol --> idem --> appr --> cred --> prov --> aud

  classDef io fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.4px;
  classDef comp fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.4px;
```

---

### PlantUML C4 equivalent (optional)

```plantuml
@startuml
!include https://raw.githubusercontent.com/plantuml-stdlib/C4-PlantUML/master/C4_Container.puml
Person(user, "Enterprise user")
System_Boundary(c, "MCP Integration Platform") {
  Container(ag, "AI Agent", "Plan + select tools")
  Container(gwy, "AgentCore Gateway", "MCP endpoint")
  Container(idn, "AgentCore Identity", "Outbound OAuth")
  Container(crm, "CRM MCP", "Salesforce adapter")
}
System_Ext(sf, "Salesforce")
Rel(user, ag, "Request + JWT")
Rel(ag, gwy, "MCP")
Rel(gwy, crm, "Invoke tool")
Rel(crm, sf, "Per-user OAuth")
@enduml
```
