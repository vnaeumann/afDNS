"""Revocation entries and the signed revocation list."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any

from . import canonical, crypto, ids, timeutil

REVOCATION_SCHEMA_VERSION = "0.1.0"
REVOCATION_TTL_SECONDS = 30
REASON_CODES = frozenset(
    {
        "buyer_revoked",
        "seller_revoked",
        "root_policy",
        "key_compromise",
        "agent_withdrawn",
        "org_delisted",
        "court_order",
        "security_incident",
    }
)
_TYPES = frozenset({"grant", "key", "agent", "org"})
_TYP = "afdns-revocation+jws"


def new_entry(
    *,
    type: str,
    subject: str,
    now: datetime,
    reason_code: str,
    grant_id: str | None = None,
    memo_id: str | None = None,
) -> dict[str, Any]:
    if type not in _TYPES:
        raise ValueError(f"unknown revocation type: {type}")
    if reason_code not in REASON_CODES:
        raise ValueError(f"unknown revocation reason code: {reason_code}")
    entry: dict[str, Any] = {
        "revocation_id": ids.new_id("rev"),
        "type": type,
        "subject": subject,
        "effective_at": timeutil.rfc3339(now),
        "reason_code": reason_code,
    }
    if grant_id is not None:
        entry["grant_id"] = grant_id
    if memo_id is not None:
        entry["memo_id"] = memo_id
    return entry


def entry_from_row(row: sqlite3.Row) -> dict[str, Any]:
    entry = {
        "revocation_id": row["revocation_id"],
        "type": row["type"],
        "subject": row["subject"],
        "effective_at": row["effective_at"],
        "reason_code": row["reason_code"],
    }
    if row["grant_id"] is not None:
        entry["grant_id"] = row["grant_id"]
    if row["memo_id"] is not None:
        entry["memo_id"] = row["memo_id"]
    return entry


def find(
    conn: sqlite3.Connection,
    *,
    grant_id: str | None = None,
    org_id: str | None = None,
    agent_id: str | None = None,
    kid: str | None = None,
) -> sqlite3.Row | None:
    """Return the highest-priority revocation covering any subject, if any."""
    clauses: list[str] = []
    params: list[Any] = []
    if grant_id is not None:
        clauses.append("(type = 'grant' AND subject = ?)")
        params.append(grant_id)
    if org_id is not None and agent_id is not None:
        clauses.append("(type = 'agent' AND subject = ?)")
        params.append(f"{org_id}:{agent_id}")
    if org_id is not None:
        clauses.append("(type = 'org' AND subject = ?)")
        params.append(org_id)
    if kid is not None:
        clauses.append("(type = 'key' AND subject = ?)")
        params.append(kid)
    if not clauses:
        return None
    row = conn.execute(
        "SELECT * FROM revocations WHERE "
        + " OR ".join(clauses)
        + " ORDER BY CASE type WHEN 'grant' THEN 0 WHEN 'agent' THEN 1 "
        "WHEN 'org' THEN 2 ELSE 3 END, version ASC LIMIT 1",
        tuple(params),
    ).fetchone()
    return row


def current_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM revocation_versions").fetchone()
    return int(row["v"])


def build_list(
    entries: list[dict[str, Any]], *, version: int, now: datetime
) -> dict[str, Any]:
    return {
        "schema_version": REVOCATION_SCHEMA_VERSION,
        "version": version,
        "issued_at": timeutil.rfc3339(now),
        "expires_at": timeutil.rfc3339(now + timedelta(seconds=REVOCATION_TTL_SECONDS)),
        "entries": entries,
    }


def sign_list(obj: dict[str, Any], private_pem: str, kid: str) -> dict[str, Any]:
    jws = crypto.sign_jws(
        canonical.canonical_bytes(obj), private_pem, kid, _TYP
    )
    return {"alg": "EdDSA", "kid": kid, "jws": jws}


__all__ = [
    "REVOCATION_SCHEMA_VERSION",
    "REVOCATION_TTL_SECONDS",
    "REASON_CODES",
    "new_entry",
    "entry_from_row",
    "find",
    "current_version",
    "build_list",
    "sign_list",
]
