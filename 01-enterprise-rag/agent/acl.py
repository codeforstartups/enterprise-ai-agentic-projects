"""Tenant- and department-aware access control for retrieval.

The agent never trusts the client for authorization. The principal is derived from
the verified JWT claims that AgentCore/API Gateway forward (tenant_id, department,
custom:roles). We turn that principal into a Bedrock metadata RetrievalFilter that is
applied server-side, so a caller can only ever retrieve chunks their tenant +
department/clearance allow. This is the enforcement point referenced in the C4
component diagram ("Tenant + permission resolver").

Document metadata convention (see documents/README.md and the *.metadata.json sidecars):
  {
    "metadataAttributes": {
      "tenant_id":   {"value": {"type": "STRING", "stringValue": "icici"}, ...},
      "department":  {"value": {"type": "STRING", "stringValue": "hr"}, ...},
      "audience":    {"value": {"type": "STRING_LIST", ...}},   # who may read: ["hr","all"]
      "doc_type":    {"value": {"type": "STRING", "stringValue": "policy"}, ...},
      "sensitivity": {"value": {"type": "STRING", "stringValue": "internal"}, ...}
    }
  }
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Departments recognised by the UI persona selector.
DEPARTMENTS = {"hr", "engineering", "accounts", "legal", "operations", "customer"}

# A customer-facing principal may only ever see public documents.
PUBLIC_AUDIENCE = "public"
ALL_AUDIENCE = "all"


@dataclass
class Principal:
    tenant_id: str
    department: str = "customer"
    roles: list[str] = field(default_factory=list)
    user_id: str = "anonymous"

    @property
    def is_admin(self) -> bool:
        return "kb-admin" in self.roles or "admin" in self.roles

    @property
    def is_customer(self) -> bool:
        return self.department == "customer" and not self.roles


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    """Build a Principal from verified JWT claims (Cognito id/access token)."""
    roles_raw = claims.get("custom:roles") or claims.get("cognito:groups") or ""
    if isinstance(roles_raw, str):
        roles = [r.strip() for r in roles_raw.split(",") if r.strip()]
    else:
        roles = list(roles_raw)
    dept = (claims.get("custom:department") or claims.get("department") or "customer").lower()
    if dept not in DEPARTMENTS:
        dept = "customer"
    return Principal(
        tenant_id=(claims.get("custom:tenant_id") or claims.get("tenant_id") or "").strip(),
        department=dept,
        roles=roles,
        user_id=claims.get("sub") or claims.get("email") or "anonymous",
    )


def build_retrieval_filter(p: Principal) -> dict[str, Any] | None:
    """Translate a principal into a Bedrock RetrievalFilter enforced server-side.

    - Always scope to the caller's tenant (hard multi-tenant isolation).
    - Customers: only documents whose audience includes "public".
    - Admins: tenant scope only (may read every department in their tenant).
    - Everyone else: documents whose audience includes their department or "all".
    """
    clauses: list[dict[str, Any]] = []

    if p.tenant_id:
        clauses.append({"equals": {"key": "tenant_id", "value": p.tenant_id}})

    if p.is_customer:
        clauses.append({"listContains": {"key": "audience", "value": PUBLIC_AUDIENCE}})
    elif not p.is_admin:
        clauses.append(
            {
                "orAll": [
                    {"listContains": {"key": "audience", "value": p.department}},
                    {"listContains": {"key": "audience", "value": ALL_AUDIENCE}},
                ]
            }
        )
    # Admin: no audience clause -> full tenant visibility.

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"andAll": clauses}
