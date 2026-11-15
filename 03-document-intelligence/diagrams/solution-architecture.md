# Pinpole Solution Architecture — Document Intelligence

```mermaid
flowchart TB
  src([Scans · Email · APIs]):::person
  subgraph aws[AWS Account · ap-south-1]
    s3[(S3 landing + archive)]:::store
    subgraph evt[Event-driven ingestion]
      eb[EventBridge]:::aws
      q[SQS]:::aws
      dlq[(DLQ)]:::sec
    end
    subgraph proc[Processing]
      sfn[Step Functions]:::aws
      wrk[Lambda workers]:::aws
      tx[Textract]:::aws
      vlm[Bedrock VLM]:::aws
      a2i[A2I human review]:::sec
    end
    subgraph idx[Index + store]
      emb[Bedrock embeddings]:::aws
      oss[(OpenSearch Serverless)]:::store
      ddb[(DynamoDB<br/>jobs · versions · lineage)]:::store
    end
    api[API Gateway + Lambda<br/>retrieval API]:::aws
    kms[KMS]:::sec
    subgraph obs[Observability → Pinpole]
      cw[CloudWatch metrics/logs]:::aws
      pin[[Pinpole Dashboard<br/>throughput · DLQ depth · confidence · cost]]:::pin
    end
  end

  src --> s3 --> eb --> q --> sfn --> wrk
  q -. poison .-> dlq
  wrk --> tx
  wrk --> vlm
  wrk --> a2i
  wrk --> emb --> oss
  wrk --> ddb
  api --> oss
  api --> ddb
  s3 -. encrypt .-> kms
  wrk -.-> cw
  sfn -.-> cw
  cw --> pin

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef pin fill:#232f3e,stroke:#ed7100,color:#ffffff,stroke-width:2px;
```

**Pinpole surfaces:** queue depth and DLQ depth, documents/min throughput, extraction confidence distribution, A2I review backlog, and per-stage cost — the operational signals that separate a demo from a production pipeline.
