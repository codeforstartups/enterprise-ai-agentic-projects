# C4 Model — Secure Enterprise Chat Agent

## Level 1 — System Context

```mermaid
flowchart TB
  emp([Employee · role + dept + tenant]):::person
  sys[["Secure Chat Agent<br/>identity-aware answers only"]]:::system
  idp[Amazon Cognito<br/>IdP / JWT]:::ext
  avp[Verified Permissions<br/>Cedar policy engine]:::ext
  bedrock[Amazon Bedrock]:::ext

  emp -->|authenticated chat| sys
  sys -->|authN| idp
  sys -->|authZ decision| avp
  sys -->|generate| bedrock

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef system fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:2px;
  classDef ext fill:#f4f6f8,stroke:#8a95a3,color:#16191f,stroke-width:1.2px;
```

## Level 2 — Container (security architecture)

```mermaid
flowchart TB
  user([Authenticated user]):::person
  fe[Next.js App]:::fe
  cog[Amazon Cognito<br/>OIDC · OAuth2 · JWT]:::sec
  gw[API Gateway<br/>+ JWT authorizer]:::sec
  az{Policy Decision Point<br/>Verified Permissions / Cedar<br/>RBAC · ABAC · ACL}:::pol
  ac[AgentCore Runtime]:::agent
  rag[(Authorized RAG<br/>filtered docs)]:::store
  acl[(DynamoDB<br/>doc ACL + conversations)]:::store
  tool[Authorized tools<br/>least privilege]:::aws

  user --> fe --> cog
  fe --> gw --> az --> ac
  ac --> rag
  ac --> tool
  az --> acl
  az -. enforce .-> rag
  az -. enforce .-> tool

  classDef person fill:#eef0f2,stroke:#232f3e,color:#16191f,stroke-width:1.5px;
  classDef fe fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.5px;
  classDef sec fill:#fdecec,stroke:#d13212,color:#16191f,stroke-width:1.5px;
  classDef pol fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
  classDef agent fill:#f4ecff,stroke:#8c4fff,color:#16191f,stroke-width:1.5px;
  classDef store fill:#eef6e6,stroke:#1a7f37,color:#16191f,stroke-width:1.5px;
  classDef aws fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.5px;
```

## Level 3 — Component (authorization pipeline)

```mermaid
flowchart TB
  jwt[/JWT/]:::io
  val[Token validator<br/>sig · iss · exp · aud]:::comp
  prin[Principal + tenant resolver]:::comp
  pdp[Cedar PDP<br/>RBAC+ABAC+ACL]:::comp
  filt[Retrieval filter<br/>applied pre-context]:::comp
  recheck[Pre-tool re-check]:::comp
  audit[Audit logger]:::comp

  jwt --> val --> prin --> pdp --> filt
  pdp --> recheck
  pdp --> audit

  classDef io fill:#eaf2fb,stroke:#146eb4,color:#16191f,stroke-width:1.4px;
  classDef comp fill:#fff2e2,stroke:#ed7100,color:#16191f,stroke-width:1.4px;
```

---

### PlantUML C4 equivalent (optional)

```plantuml
@startuml
!include https://raw.githubusercontent.com/plantuml-stdlib/C4-PlantUML/master/C4_Container.puml
Person(emp, "Employee", "role+dept+tenant")
System_Boundary(c, "Secure Chat Agent") {
  Container(gw, "API Gateway", "JWT authorizer")
  Container(az, "Verified Permissions", "Cedar PDP")
  Container(ac, "AgentCore Runtime", "Chat")
  ContainerDb(acl, "DynamoDB", "ACL + conversations")
}
Rel(emp, gw, "Chat + JWT")
Rel(gw, az, "Authorize")
Rel(az, ac, "Principal context")
@enduml
```
