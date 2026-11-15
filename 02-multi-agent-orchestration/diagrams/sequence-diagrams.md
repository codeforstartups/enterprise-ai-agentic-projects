# Sequence Diagrams — Multi-Agent Orchestration

## 1. Supervisor delegation with parallel execution + HITL

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant SF as Step Functions
  participant S as Supervisor
  participant R as Researcher
  participant A as Analyst
  participant C as Compliance
  participant H as Human
  participant Rep as Reporting
  U->>SF: Start request
  SF->>S: Plan + decompose
  par Parallel delegation
    S->>R: Research task
    S->>A: Financial analysis
    S->>C: Risk & policy check
  end
  R-->>S: Findings
  A-->>S: Metrics
  C-->>S: Compliance result
  SF->>H: Approval gate (waitForTaskToken)
  H-->>SF: Approved
  SF->>Rep: Synthesize + validate schema
  Rep-->>U: Executive report
```

## 2. Memory read/write (shared + per-agent)

```mermaid
sequenceDiagram
  autonumber
  participant S as Supervisor
  participant M as AgentCore Memory
  participant A as Analyst
  S->>M: Read shared context (session)
  M-->>S: Prior findings + constraints
  S->>A: Delegate with scoped context
  A->>M: Write per-agent working memory
  A-->>S: Result
  S->>M: Append validated finding to shared memory
```

## 3. Failure, retry & compensation

```mermaid
sequenceDiagram
  autonumber
  participant SF as Step Functions
  participant A as Analyst
  participant DLQ as SQS DLQ
  participant S as Supervisor
  SF->>A: Analysis task (timeout 60s)
  alt Task times out / errors
    SF->>SF: Retry (exp backoff, max 3)
    SF->>DLQ: Park after max retries
    SF->>S: Compensate (mark degraded, continue w/o analyst)
  else Success
    A-->>SF: Result
  end
  SF-->>S: Aggregate available results
```
