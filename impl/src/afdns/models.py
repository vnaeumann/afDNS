"""Typed shapes for afDNS protocol objects.

These mirror the JSON field names in the spec and schemas. They are typing
aids only; validation lives in ``validation.py`` and the registry.
"""

from __future__ import annotations

from typing import Any, TypedDict


class ManifestRequired(TypedDict):
    schema_version: str
    org_id: str
    agent_id: str
    display_name: str
    description: str
    service_type: str
    execution: str
    capabilities: list[dict[str, Any]]
    protocols: list[dict[str, Any]]
    issued_at: str
    expires_at: str
    visibility: str


class Manifest(ManifestRequired, total=False):
    version: str
    documentation_url: str
    contact: dict[str, Any]
    model_policy: dict[str, Any]
    price: dict[str, Any]
    data_classes: list[str]
    sla: dict[str, Any]
    attestations: list[dict[str, Any]]
    extensions: dict[str, Any]


class MemoRequired(TypedDict):
    memo_id: str
    schema_version: str
    state: str
    buyer: dict[str, Any]
    seller: dict[str, Any]
    purpose: str
    scopes: list[str]
    data_classes: list[str]
    requested_ttl_seconds: int
    max_calls: int
    price_ack: dict[str, Any]
    approval: str
    created_at: str
    expires_at: str
    buyer_signature: dict[str, Any]


class Memo(MemoRequired, total=False):
    approved_ttl_seconds: int
    seller_signature: dict[str, Any]
    counter: dict[str, Any]
    callback: str
    labels: dict[str, str]
    supersedes_memo_id: str


class GrantClaimsRequired(TypedDict):
    iss: str
    sub: str
    aud: str
    agent_id: str
    scope: list[str]
    memo_id: str
    grant_id: str
    jti: str
    iat: int
    exp: int
    cnf: dict[str, str]


class GrantClaims(GrantClaimsRequired, total=False):
    budget: dict[str, Any]
    price_version: str
    policy_version: int
    user_ref: str


class RevocationEntryRequired(TypedDict):
    revocation_id: str
    type: str
    subject: str
    effective_at: str
    reason_code: str


class RevocationEntry(RevocationEntryRequired, total=False):
    grant_id: str
    memo_id: str
    org_id: str
    agent_id: str


class RevocationList(TypedDict):
    schema_version: str
    version: int
    issued_at: str
    expires_at: str
    entries: list[RevocationEntry]
    signature: dict[str, Any]


class AuditEventRequired(TypedDict):
    event_id: str
    type: str
    timestamp: str
    actor_org: str


class AuditEvent(AuditEventRequired, total=False):
    target_org: str
    agent_id: str
    memo_id: str
    grant_id: str
    user_ref: str
    decision: str
    policy_version: int
    reason_code: str


__all__ = [
    "Manifest",
    "Memo",
    "GrantClaims",
    "RevocationEntry",
    "RevocationList",
    "AuditEvent",
]
