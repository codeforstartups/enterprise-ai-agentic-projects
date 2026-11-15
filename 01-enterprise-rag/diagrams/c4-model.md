# C4 Model — Enterprise RAG Platform

> Palette: AWS Squid Ink `#232f3e` + Smile orange `#ed7100`. Rendered as styled flowcharts for reliability in every Mermaid viewer. A PlantUML C4 equivalent is at the bottom.

## Level 1 — System Context

```mermaid
flowchart TB
  emp([Employee<br/>HR · Legal · Finance · Eng]):::person
  admin([Knowledge Admin]):::person
  sys[["Enterprise RAG Platform<br/>answers questions with cited evidence"]]:::system
  cognito[Amazon Cognito<br/>identity provider]:::ext
  bedrock[Amazon Bedrock<br/>models + embeddings]:::ext
  sources[(Enterprise document sources<br/>SharePoint · Drives · Wikis)]:::ext

  emp -->|asks questions| sys
  admin -->|manages sources & tenants| sys
  sys -->|authenticates| cognito
  sys -->|embeds + generates| bedrock
  sources -->|documents| sys

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef system fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:2px;
  classDef ext fill:#f4f6f8,stroke:#8a95a3,color:#16191f,stroke-width:1.2px;
```

## Level 2 — Container

```mermaid
flowchart TB
  user([Employee]):::person

  subgraph edge[Edge / App]
    fe[Next.js Portal<br/>CloudFront + S3]:::fe
    api[API Gateway HTTP API<br/>+ Lambda authorizer]:::aws
  end

  subgraph ingest[Ingestion plane]
    s3[(S3 — raw documents)]:::store
    ev[EventBridge + SQS]:::aws
    sfn[Step Functions<br/>ingestion workflow]:::aws
    tx[Textract / Bedrock<br/>extract + chunk]:::aws
    emb[Bedrock Embeddings]:::aws
  end

  subgraph retrieve[Retrieval plane]
    agent[AgentCore Runtime<br/>RAG orchestration]:::agent
    oss[(OpenSearch Serverless<br/>vector + keyword)]:::store
    ddb[(DynamoDB<br/>doc + chunk metadata)]:::store
    model[Bedrock Claude]:::aws
  end

  cognito[Amazon Cognito]:::sec
  cw[CloudWatch + AgentCore Obs.]:::aws

  user --> fe --> api
  api --> cognito
  api --> agent
  s3 --> ev --> sfn --> tx --> emb --> oss
  sfn --> ddb
  agent --> oss
  agent --> ddb
  agent --> model
  agent -.-> cw

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef fe fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
```

## Level 3 — Component (Retrieval service inside AgentCore)

```mermaid
flowchart TB
  inq[/User question + JWT/]:::io
  subgraph rag[RAG Orchestrator]
    guard[Tenant + permission resolver]:::comp
    hybrid[Hybrid retriever<br/>BM25 + kNN]:::comp
    rerank[Reranker<br/>cross-encoder]:::comp
    ctx[Context builder<br/>token budget]:::comp
    cite[Citation mapper]:::comp
  end
  oss[(OpenSearch Serverless)]:::store
  ddb[(DynamoDB metadata)]:::store
  model[Bedrock Claude]:::aws
  out[/Answer + citations/]:::io

  inq --> guard --> hybrid --> oss
  hybrid --> rerank --> ctx --> model --> cite --> out
  guard --> ddb
  cite --> ddb

  classDef io fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.4px;
  classDef comp fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.4px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.4px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.4px;
```

---

### PlantUML C4 equivalent (optional)

```plantuml
@startuml
!include https://raw.githubusercontent.com/plantuml-stdlib/C4-PlantUML/master/C4_Container.puml
LAYOUT_WITH_LEGEND()
Person(emp, "Employee", "Asks questions")
System_Boundary(c, "Enterprise RAG Platform") {
  Container(fe, "Next.js Portal", "CloudFront + S3")
  Container(api, "API Gateway + Lambda", "HTTP API")
  Container(agent, "AgentCore Runtime", "RAG orchestration")
  ContainerDb(oss, "OpenSearch Serverless", "Vector + keyword")
  ContainerDb(ddb, "DynamoDB", "Metadata")
}
System_Ext(bedrock, "Amazon Bedrock", "Models + embeddings")
Rel(emp, fe, "Uses")
Rel(fe, api, "Calls", "HTTPS/JWT")
Rel(api, agent, "Invokes")
Rel(agent, oss, "Hybrid retrieval")
Rel(agent, ddb, "Metadata + ACL")
Rel(agent, bedrock, "Embeds + generates")
@enduml
```
