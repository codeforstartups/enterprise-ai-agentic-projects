# Sequence Diagrams — Enterprise RAG Platform

## 1. Ingestion (happy path)

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant S3 as S3 (raw)
  participant EV as EventBridge/SQS
  participant SF as Step Functions
  participant TX as Textract/Bedrock
  participant EM as Bedrock Embeddings
  participant OS as OpenSearch Serverless
  participant DD as DynamoDB
  U->>S3: PUT document (tenant-scoped prefix)
  S3->>EV: ObjectCreated event
  EV->>SF: Start ingestion workflow
  SF->>TX: Extract text + layout
  TX-->>SF: Text + blocks
  SF->>SF: Chunk (semantic, overlap)
  SF->>EM: Embed chunks
  EM-->>SF: Vectors
  SF->>OS: Upsert vectors + keyword fields
  SF->>DD: Write doc + chunk metadata (tenant_id, acl)
  DD-->>U: Status = INDEXED
```

## 2. Query → cited answer

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant API as API Gateway
  participant AC as AgentCore Runtime
  participant DD as DynamoDB (ACL)
  participant OS as Hybrid Search
  participant RR as Reranker
  participant M as Bedrock Claude
  U->>API: POST /ask (question + JWT)
  API->>API: Validate JWT (sig/iss/exp/aud)
  API->>AC: Invoke with principal + tenant
  AC->>DD: Resolve allowed doc scope
  AC->>OS: BM25 + kNN query (tenant filter)
  OS-->>AC: Candidate chunks
  AC->>RR: Rerank top-N
  RR-->>AC: Top-k passages
  AC->>M: Prompt + grounded context
  M-->>AC: Answer + source spans
  AC-->>U: Answer + citations
```

## 3. Deletion & index synchronization (failure-aware)

```mermaid
sequenceDiagram
  autonumber
  participant Adm as Admin
  participant API as API Gateway
  participant SF as Step Functions
  participant OS as OpenSearch
  participant DD as DynamoDB
  participant DLQ as Dead-letter queue
  Adm->>API: DELETE /documents/{id}
  API->>SF: Start deletion workflow
  SF->>OS: Delete vectors by doc_id
  alt OpenSearch delete fails
    SF->>DLQ: Record failed op (retryable)
    DLQ-->>SF: Redrive after backoff
  else success
    SF->>DD: Mark doc DELETED + tombstone chunks
    DD-->>Adm: Confirmed — retrieval excludes doc immediately
  end
```
