# Pinpole Solution Architecture — MCP Integration Platform

```mermaid
flowchart TB
  user([Enterprise user]):::person
  subgraph aws[AWS Account · ap-south-1]
    cog[Amazon Cognito<br/>inbound JWT]:::sec
    ag[AgentCore Runtime<br/>planner]:::agent
    gwy[AgentCore Gateway<br/>MCP · discovery · policy]:::aws
    idn[AgentCore Identity<br/>outbound OAuth]:::sec
    sm[Secrets Manager + KMS]:::sec
    subgraph mcp[MCP target adapters · Lambda]
      crm[Salesforce]:::m
      itsm[ServiceNow]:::m
      com[Slack]:::m
    end
    audit[(DynamoDB<br/>idempotency + audit)]:::store
    subgraph obs[Observability → Pinpole]
      cw[CloudWatch + AgentCore Obs.]:::aws
      pin[[Pinpole Dashboard<br/>tool calls · approvals · rate limits · audit]]:::pin
    end
  end
  sf[(Salesforce)]:::ext
  snow[(ServiceNow)]:::ext
  slack[(Slack)]:::ext

  user --> cog --> ag --> gwy
  gwy --> crm --> sf
  gwy --> itsm --> snow
  gwy --> com --> slack
  gwy --> idn --> sm
  gwy --> audit
  gwy -.-> cw
  cw --> pin

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef m fill:#fce9f2,stroke:#e7157b,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef ext fill:#f4f6f8,stroke:#8a95a3,color:#16191f,stroke-width:1.2px;
  classDef pin fill:#232f3e,stroke:#ed7100,color:#ffffff,stroke-width:2px;
```

**Pinpole surfaces:** tool-call volume per provider, approval queue for mutations, rate-limit/quota headroom, MCP-server health & fallbacks, and the full read/write audit trail — governance for agents that change real CRM data.
