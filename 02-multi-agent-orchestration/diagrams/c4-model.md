# C4 Model — Multi-Agent Enterprise Orchestration

## Level 1 — System Context

```mermaid
flowchart TB
  user([Business user]):::person
  sys[["Multi-Agent BI Platform<br/>answers cross-department questions"]]:::system
  bedrock[Amazon Bedrock]:::ext
  rag[Enterprise RAG Platform<br/>Project 01]:::ext
  data[(Finance / Market data APIs)]:::ext

  user -->|complex request| sys
  sys -->|reasoning| bedrock
  sys -->|retrieval| rag
  sys -->|metrics| data

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef system fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:2px;
  classDef ext fill:#f4f6f8,stroke:#8a95a3,color:#16191f,stroke-width:1.2px;
```

## Level 2 — Container

```mermaid
flowchart TB
  user([User]):::person
  api[API Gateway + Lambda]:::aws
  sup{{Supervisor Agent<br/>AgentCore Runtime}}:::agent
  sfn[Step Functions<br/>deterministic workflow]:::aws
  subgraph specialists[Specialist agents · AgentCore Runtime]
    r[Researcher]:::agent
    a[Analyst]:::agent
    c[Compliance]:::agent
    rep[Reporting]:::agent
  end
  mem[(AgentCore Memory<br/>shared + per-agent)]:::store
  state[(DynamoDB<br/>task + workflow state)]:::store
  sqs[SQS delegation]:::aws
  model[Bedrock Claude]:::aws
  hitl[Human approval<br/>SNS / email]:::sec

  user --> api --> sfn --> sup
  sup --> sqs --> r
  sqs --> a
  sqs --> c
  r --> rep
  a --> rep
  c --> rep
  sup <--> mem
  sup <--> state
  sup --> model
  sfn -->|waitForTaskToken| hitl
  rep --> user

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
```

## Level 3 — Component (Supervisor Agent)

```mermaid
flowchart TB
  inq[/Request/]:::io
  plan[Planner<br/>decompose + route]:::comp
  dele[Delegator<br/>handoff contracts]:::comp
  agg[Aggregator<br/>schema validation]:::comp
  comp[Compensator<br/>retry / rollback]:::comp
  memc[Memory client]:::comp
  out[/Executive report/]:::io

  inq --> plan --> dele --> agg --> out
  agg --> comp
  plan --> memc
  agg --> memc

  classDef io fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.4px;
  classDef comp fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.4px;
```

---

### PlantUML C4 equivalent (optional)

```plantuml
@startuml
!include https://raw.githubusercontent.com/plantuml-stdlib/C4-PlantUML/master/C4_Container.puml
Person(user, "Business user")
System_Boundary(c, "Multi-Agent BI Platform") {
  Container(sup, "Supervisor Agent", "AgentCore Runtime")
  Container(spec, "Specialist agents", "Researcher/Analyst/Compliance/Reporting")
  Container(sfn, "Step Functions", "Deterministic workflow")
  ContainerDb(mem, "AgentCore Memory", "Shared + per-agent")
  ContainerDb(state, "DynamoDB", "Task state")
}
Rel(user, sfn, "Request")
Rel(sfn, sup, "Invoke")
Rel(sup, spec, "Delegate")
Rel(sup, mem, "Read/write")
@enduml
```
