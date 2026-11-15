# Pinpole Solution Architecture — Multi-Agent Orchestration

```mermaid
flowchart TB
  user([Business user]):::person
  subgraph aws[AWS Account · ap-south-1]
    cog[Amazon Cognito]:::sec
    apigw[API Gateway + Lambda]:::aws
    subgraph orch[Orchestration]
      sfn[Step Functions<br/>workflow + HITL]:::aws
      sup[AgentCore Runtime<br/>Supervisor]:::agent
      sqs[SQS delegation + DLQ]:::aws
    end
    subgraph agents[Specialist agents]
      r[Researcher]:::agent
      a[Analyst]:::agent
      c[Compliance]:::agent
      rep[Reporting]:::agent
    end
    mem[(AgentCore Memory)]:::store
    state[(DynamoDB state)]:::store
    bedrock[Amazon Bedrock Claude]:::aws
    sns[SNS / email approvals]:::sec
    kms[KMS]:::sec
    subgraph obs[Observability → Pinpole]
      cw[CloudWatch + AgentCore Obs.]:::aws
      pin[[Pinpole Dashboard<br/>agent traces · gate status · cost]]:::pin
    end
  end

  user --> apigw --> sfn --> sup
  apigw --> cog
  sup --> sqs --> r
  sqs --> a
  sqs --> c
  r --> rep
  a --> rep
  c --> rep
  sup <--> mem
  sup <--> state
  sup --> bedrock
  sfn --> sns
  state -. encrypt .-> kms
  sup -.-> cw
  sfn -.-> cw
  cw --> pin

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef pin fill:#232f3e,stroke:#ed7100,color:#ffffff,stroke-width:2px;
```

**Teaching point:** agents handle dynamic reasoning and delegation; Step Functions owns the deterministic, auditable workflow and the human approval gate. Pinpole surfaces per-agent traces, approval-gate status, retries and token cost.
