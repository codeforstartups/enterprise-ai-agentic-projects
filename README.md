# Enterprise AI Agentic Projects — nitmonk × Pinpole

Five production-oriented enterprise AI architectures on **AWS + Amazon Bedrock AgentCore**, each documented the way a Principal AI Solution Architect would: C4 model, sequence diagrams, a Pinpole solution-architecture view, and deployable Terraform.

| # | Project | Folder | Core challenge |
|---|---------|--------|----------------|
| 01 | Enterprise RAG Platform | `01-enterprise-rag/` | Hybrid retrieval, multi-tenant isolation, citations |
| 02 | Multi-Agent Orchestration | `02-multi-agent-orchestration/` | Supervisor + specialists, HITL, state |
| 03 | Document Intelligence | `03-document-intelligence/` | Event-driven ingestion, OCR/VLM, DLQ |
| 04 | Secure Chat Agent | `04-secure-chat-agent/` | JWT + RBAC + ABAC + ACL, zero-trust |
| 05 | MCP Integration Platform | `05-mcp-integration-platform/` | MCP, Salesforce, inbound/outbound OAuth |

## Folder layout (identical in every project)

```
NN-project/
├── README.md
├── diagrams/
│   ├── c4-model.md              # C4 L1 Context + L2 Container + L3 Component (Mermaid)
│   ├── sequence-diagrams.md     # happy path · auth · failure/retry (Mermaid)
│   └── solution-architecture.md # Pinpole AWS solution-architecture view (Mermaid)
└── infra/terraform/
    ├── providers.tf
    ├── variables.tf
    ├── main.tf
    ├── outputs.tf
    └── terraform.tfvars.example
```

## Showing the diagrams in the browser (per tab)

Each project's `diagrams/` folder has the diagrams **two ways**:

- **`*.md`** — readable docs with fenced ` ```mermaid ` blocks (great on GitHub / VS Code preview).
- **`diagrams/mmd/*.mmd`** — the **same diagrams as raw Mermaid code, one per file**, with no Markdown heading and no code fence. Use these for a live editor.

### ⚠️ Using mermaid.live
Paste **only the diagram body** — a `.mmd` file's whole contents, or the lines *between* ` ```mermaid ` and ` ``` ` inside a `.md`. Do **not** paste the `# heading` or the ` ```mermaid ` fence lines: mermaid.live then throws `UnknownDiagramError: No diagram type detected` because it reads the `#` line first. The `.mmd` files avoid this — their first line is already `sequenceDiagram` / `flowchart`.

Three ways to render in separate tabs:
1. **mermaid.live** — open <https://mermaid.live>, paste the contents of a `.mmd` file. Clean, zoomable, exports PNG/SVG.
2. **GitHub** — push this repo; GitHub renders the `.md` Mermaid blocks natively. Open each file in its own tab.
3. **VS Code** — "Markdown Preview Mermaid Support" extension → open preview to the side.

The C4 diagrams are styled flowcharts (reliable in every viewer) with an AWS palette; sequence diagrams use native `sequenceDiagram`. A PlantUML C4 equivalent is also included at the bottom of each `c4-model.md` if you prefer PlantUML.

## Deploying with Terraform → Pinpole dashboard

```bash
cd NN-project/infra/terraform
cp terraform.tfvars.example terraform.tfvars   # fill in values
terraform init
terraform plan
terraform apply
```

Each stack emits `pinpole_registration` outputs (stack name, region, key resource ARNs, the CloudWatch log group, and a dashboard metadata JSON) so you can register the deployed stack on your Pinpole dashboard.

> **AgentCore note:** Amazon Bedrock AgentCore Runtime/Gateway/Identity are newer and only partially covered by the AWS Terraform provider. Where a first-class resource isn't yet available, the Terraform provisions everything around the agent (identity, networking, data, IAM, observability) and a `null_resource` + `awscc`/CLI hook is marked with `# AGENTCORE:` so you can wire the agent via the AgentCore starter toolkit or CDK. This is called out explicitly rather than faked.

---
Generated for the nitmonk "AI Solution Architect" hands-on series. Illustrative reference architectures — review IAM, networking and quotas before any production use.
