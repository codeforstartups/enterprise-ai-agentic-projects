# Pinpole Solution Architecture — Enterprise RAG Platform

AWS deployment view with trust boundaries and the Pinpole observability surface. This is the diagram to screen-share as the "solution architecture" for this project.

```mermaid
flowchart TB
  user([Employee]):::person

  subgraph aws[AWS Account · ap-south-1]
    direction TB
    subgraph edge[Edge / Public]
      cf[CloudFront + WAF]:::net
      cog[Amazon Cognito<br/>User Pool · OAuth2/JWT]:::sec
    end

    subgraph vpc[VPC 10.0.0.0/16]
      direction TB
      subgraph pub[Public subnets]
        nat[NAT Gateway]:::net
      end
      subgraph priv[Private subnets]
        apigw[API Gateway HTTP API]:::aws
        lam[Lambda — API + ingestion]:::aws
        agent[AgentCore Runtime<br/>RAG orchestration]:::agent
      end
      subgraph data[Data plane · VPC endpoints]
        s3[(S3 — documents)]:::store
        oss[(OpenSearch Serverless<br/>vector + keyword)]:::store
        ddb[(DynamoDB — metadata/ACL)]:::store
      end
    end

    subgraph async[Event + processing]
      ev[EventBridge]:::aws
      sqs[SQS + DLQ]:::aws
      sfn[Step Functions]:::aws
      tx[Textract]:::aws
    end

    bedrock[Amazon Bedrock<br/>Claude + Embeddings]:::aws
    kms[KMS]:::sec
    sm[Secrets Manager]:::sec

    subgraph obs[Observability → Pinpole]
      cw[CloudWatch Logs/Metrics<br/>+ AgentCore Observability]:::aws
      pin[[Pinpole Dashboard<br/>health · latency · cost · traces]]:::pin
    end
  end

  user --> cf --> apigw
  cf --> cog
  apigw --> lam --> agent
  s3 --> ev --> sqs --> sfn --> tx
  sfn --> oss
  sfn --> ddb
  agent --> oss
  agent --> ddb
  agent --> bedrock
  lam -. secrets .-> sm
  data -. encrypt .-> kms
  agent -.-> cw
  lam -.-> cw
  sfn -.-> cw
  cw --> pin

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef net fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef pin fill:#232f3e,stroke:#ed7100,color:#ffffff,stroke-width:2px;
```

**Trust boundaries:** public edge (CloudFront/WAF/Cognito) → private compute (API GW, Lambda, AgentCore) → data plane reachable only via VPC endpoints. All stores are KMS-encrypted; retrieval authorization is enforced in the private compute tier before any content reaches the model.
