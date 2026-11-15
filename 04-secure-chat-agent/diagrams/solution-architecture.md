# Pinpole Solution Architecture — Secure Chat Agent

```mermaid
flowchart TB
  user([Employee · role+dept+tenant]):::person
  subgraph aws[AWS Account · ap-south-1]
    cf[CloudFront + WAF]:::net
    cog[Amazon Cognito<br/>groups · scopes · custom attrs]:::sec
    subgraph edge[Private compute]
      gw[API Gateway<br/>JWT authorizer]:::sec
      avp[Verified Permissions<br/>Cedar PDP]:::pol
      ac[AgentCore Runtime<br/>JWT inbound]:::agent
    end
    subgraph data[Data plane]
      acl[(DynamoDB<br/>ACL · conversations)]:::store
      oss[(OpenSearch<br/>authorized RAG)]:::store
    end
    bedrock[Amazon Bedrock + Guardrails]:::aws
    kms[KMS]:::sec
    subgraph obs[Observability → Pinpole]
      cw[CloudWatch + audit log]:::aws
      pin[[Pinpole Dashboard<br/>allow/deny rate · attacks blocked · audit]]:::pin
    end
  end

  user --> cf --> gw
  cf --> cog
  gw --> avp --> ac
  avp --> acl
  ac --> oss
  ac --> bedrock
  avp -. enforce .-> oss
  acl -. encrypt .-> kms
  avp -.-> cw
  ac -.-> cw
  cw --> pin

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef net fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef pol fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef pin fill:#232f3e,stroke:#ed7100,color:#ffffff,stroke-width:2px;
```

**Pinpole surfaces:** authorization allow/deny rate, blocked tenant-tampering and prompt-injection attempts, denied-operation audit trail, and guardrail trips — the evidence that the zero-trust model actually holds.
