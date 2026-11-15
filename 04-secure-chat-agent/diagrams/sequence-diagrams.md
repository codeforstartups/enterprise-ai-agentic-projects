# Sequence Diagrams — Secure Chat Agent

## 1. Authenticated, identity-aware retrieval + tool use

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant GW as API GW (JWT)
  participant AZ as Verified Permissions (Cedar)
  participant AC as AgentCore
  participant R as Retrieval
  participant T as Tool
  participant AUD as Audit log
  U->>GW: POST /chat (JWT)
  GW->>GW: Validate sig / iss / exp / aud (client_id)
  GW->>AZ: Resolve roles + attributes + tenant
  AZ-->>AC: Principal context (allow set)
  AC->>R: Query with permission filters (pre-context)
  R-->>AC: Only authorized docs
  AC->>AZ: isAuthorized? (before sensitive tool)
  AZ-->>AC: Allow / Deny
  AC->>T: Execute only if Allow
  AC->>AUD: Record access + denials
  AC-->>U: Answer (no unauthorized data)
```

## 2. Attack: tenant-ID tampering (defended)

```mermaid
sequenceDiagram
  autonumber
  participant U as Malicious user
  participant GW as API GW
  participant AZ as Cedar PDP
  U->>GW: Request with body tenant_id = tenant-002
  GW->>GW: Ignore body, derive tenant from JWT claim (tenant-001)
  GW->>AZ: isAuthorized(principal=tenant-001, resource=tenant-002/*)
  AZ-->>GW: DENY
  GW-->>U: 403 Forbidden (audited)
```

## 3. Permission revoked after indexing (stale-index defense)

```mermaid
sequenceDiagram
  autonumber
  participant U as User
  participant AC as AgentCore
  participant OS as Vector index (stale)
  participant AZ as Cedar PDP
  participant DD as ACL store
  U->>AC: Ask about doc-123
  AC->>OS: kNN returns doc-123 chunk
  AC->>AZ: isAuthorized(user, doc-123)?
  AZ->>DD: Current ACL (user lost access)
  DD-->>AZ: Not allowed
  AZ-->>AC: DENY
  AC-->>U: Answer excludes doc-123 (index was stale, server enforced)
```
