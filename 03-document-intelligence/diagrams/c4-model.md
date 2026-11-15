# C4 Model — Document Intelligence Platform

## Level 1 — System Context

```mermaid
flowchart TB
  biz([Operations / Claims team]):::person
  sys[["Document Intelligence Platform<br/>ingest · extract · index · serve"]]:::system
  src[(Document sources<br/>scans · email · APIs)]:::ext
  ds[Downstream apps<br/>claims · underwriting]:::ext

  src -->|documents| sys
  biz -->|monitor + review| sys
  sys -->|structured data + search| ds

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef system fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:2px;
  classDef ext fill:#f4f6f8,stroke:#8a95a3,color:#16191f,stroke-width:1.2px;
```

## Level 2 — Container (pipeline)

```mermaid
flowchart LR
  subgraph src[Sources]
    s3[(S3 landing)]:::store
  end
  subgraph evt[Event-driven ingestion]
    eb[EventBridge]:::aws
    q[SQS]:::aws
    dlq[(DLQ)]:::sec
  end
  subgraph di[Document intelligence]
    sfn[Step Functions]:::aws
    tx[Textract / Bedrock VLM]:::aws
    cls[Classify + validate]:::aws
    a2i[A2I human review]:::sec
  end
  subgraph idx[Enrich + index]
    enr[Normalize · entities · versioning]:::aws
    emb[Bedrock embeddings]:::aws
    oss[(OpenSearch Serverless)]:::store
    ddb[(DynamoDB<br/>jobs · versions · lineage)]:::store
  end
  api[[Retrieval API<br/>API GW + Lambda]]:::aws

  s3 --> eb --> q --> sfn
  q -. poison .-> dlq
  sfn --> tx --> cls
  cls -->|low confidence| a2i --> enr
  cls -->|high confidence| enr
  enr --> emb --> oss
  enr --> ddb
  api --> oss
  api --> ddb

  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
```

## Level 3 — Component (processing worker)

```mermaid
flowchart TB
  msg[/SQS message/]:::io
  idem[Idempotency + dedupe<br/>content hash]:::comp
  ext[Extractor router<br/>OCR vs VLM]:::comp
  conf[Confidence scorer]:::comp
  ver[Versioner + lineage writer]:::comp
  out[/Indexed + stored/]:::io

  msg --> idem --> ext --> conf --> ver --> out

  classDef io fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.4px;
  classDef comp fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.4px;
```

---

### PlantUML C4 equivalent (optional)

```plantuml
@startuml
!include https://raw.githubusercontent.com/plantuml-stdlib/C4-PlantUML/master/C4_Container.puml
System_Boundary(c, "Document Intelligence Platform") {
  Container(sfn, "Step Functions", "Processing orchestration")
  Container(tx, "Textract / Bedrock VLM", "Extraction")
  Container(a2i, "A2I", "Human review")
  ContainerDb(ddb, "DynamoDB", "Jobs/versions/lineage")
  ContainerDb(oss, "OpenSearch", "Index")
}
@enduml
```
