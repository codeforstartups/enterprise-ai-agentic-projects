# Sequence Diagrams — Document Intelligence

## 1. Event-driven processing with idempotency + DLQ

```mermaid
sequenceDiagram
  autonumber
  participant D as Doc source
  participant S3 as S3 landing
  participant EB as EventBridge
  participant Q as SQS
  participant W as Worker (Lambda)
  participant DD as DynamoDB
  participant X as Textract/VLM
  D->>S3: Upload document
  S3->>EB: Object Created
  EB->>Q: Enqueue (dedupe id = content hash)
  Q->>W: Deliver
  W->>DD: Check idempotency key
  alt Already processed
    DD-->>W: Skip (duplicate)
  else New
    W->>X: Extract
    X-->>W: Fields + confidence
    W->>DD: Write job + version + lineage
  end
  Note over Q,W: Failures exceed maxReceiveCount → DLQ
```

## 2. Low-confidence human review (A2I)

```mermaid
sequenceDiagram
  autonumber
  participant W as Worker
  participant CF as Confidence scorer
  participant A2I as A2I review
  participant R as Reviewer
  participant I as Index
  W->>CF: Score extraction
  alt confidence < threshold
    CF->>A2I: Create human loop
    A2I->>R: Review task
    R-->>A2I: Corrected values
    A2I-->>W: Reviewed result
  else confidence >= threshold
    CF-->>W: Accept
  end
  W->>I: Embed + index (versioned)
```

## 3. Re-index after schema migration

```mermaid
sequenceDiagram
  autonumber
  participant Adm as Admin
  participant SF as Step Functions
  participant DD as DynamoDB
  participant EM as Embeddings
  participant OS as OpenSearch
  Adm->>SF: Trigger re-index (version N+1)
  SF->>DD: Scan docs where index_version < N+1
  loop batched
    SF->>EM: Re-embed with new model/schema
    EM->>OS: Upsert new vectors (blue/green alias)
    SF->>DD: Bump index_version
  end
  SF-->>Adm: Swap alias → N+1 complete
```
