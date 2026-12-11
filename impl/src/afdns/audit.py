"""Append-only audit events.

Events carry identifiers, decisions, and reason categories. They never carry
payloads, request bodies, grants, tokens, or private keys.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from . import ids, timeutil
from .errors import AfdnsError
from .store import decode_cursor, encode_cursor, from_json

_EVENT_FIELDS = (
    "event_id",
    "type",
    "timestamp",
    "actor_org",
    "target_org",
    "agent_id",
    "memo_id",
    "grant_id",
    "user_ref",
    "decision",
    "policy_version",
    "reason_code",
)


def write_event(
    conn: sqlite3.Connection,
    *,
    type: str,
    now: datetime,
    actor_org: str | None = None,
    target_org: str | None = None,
    agent_id: str | None = None,
    memo_id: str | None = None,
    grant_id: str | None = None,
    user_ref: str | None = None,
    decision: str | None = None,
    policy_version: int | None = None,
    reason_code: str | None = None,
    receipt_digest: str | None = None,
) -> dict[str, Any]:
    """Insert one event and return its wire shape."""
    event = {
        "event_id": ids.new_id("evt"),
        "type": type,
        "timestamp": timeutil.rfc3339(now),
        "actor_org": actor_org,
        "target_org": target_org,
        "agent_id": agent_id,
        "memo_id": memo_id,
        "grant_id": grant_id,
        "user_ref": user_ref,
        "decision": decision,
        "policy_version": policy_version,
        "reason_code": reason_code,
    }
    conn.execute(
        "INSERT INTO audit_events("
        "event_id, type, timestamp, ts, actor_org, target_org, agent_id, memo_id,"
        " grant_id, user_ref, decision, policy_version, reason_code, receipt_digest"
        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            event["event_id"],
            type,
            event["timestamp"],
            timeutil.unix_seconds(now),
            actor_org,
            target_org,
            agent_id,
            memo_id,
            grant_id,
            user_ref,
            decision,
            policy_version,
            reason_code,
            receipt_digest,
        ),
    )
    if receipt_digest is not None:
        event["receipt_digest"] = receipt_digest
    return event


def event_from_row(row: sqlite3.Row) -> dict[str, Any]:
    event = {field: row[field] for field in _EVENT_FIELDS}
    if row["receipt_digest"] is not None:
        event["receipt_digest"] = row["receipt_digest"]
    return event


def _bound(value: Any, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise AfdnsError("invalid_request", f"{field} must be a timestamp")
    if isinstance(value, int):
        return value
    if isinstance(value, datetime):
        return timeutil.unix_seconds(value)
    if isinstance(value, str):
        try:
            return timeutil.unix_seconds(timeutil.parse_rfc3339(value))
        except ValueError:
            pass
    raise AfdnsError(
        "invalid_request", f"{field} must be an RFC 3339 timestamp or Unix seconds"
    )


def query_events(
    conn: sqlite3.Connection,
    *,
    actor_scope: str | None,
    event_type: str | None = None,
    org_id: str | None = None,
    agent_id: str | None = None,
    memo_id: str | None = None,
    grant_id: str | None = None,
    since: Any = None,
    until: Any = None,
    cursor: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Filtered, newest-first audit listing with offset cursors."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise AfdnsError("invalid_request", "limit must be an integer from 1 to 100")

    clauses: list[str] = []
    params: list[Any] = []
    if actor_scope is not None:
        clauses.append("(actor_org = ? OR target_org = ?)")
        params.extend([actor_scope, actor_scope])
    if event_type is not None:
        clauses.append("type = ?")
        params.append(event_type)
    if org_id is not None:
        clauses.append("(actor_org = ? OR target_org = ?)")
        params.extend([org_id, org_id])
    if agent_id is not None:
        clauses.append("agent_id = ?")
        params.append(agent_id)
    if memo_id is not None:
        clauses.append("memo_id = ?")
        params.append(memo_id)
    if grant_id is not None:
        clauses.append("grant_id = ?")
        params.append(grant_id)
    since_ts = _bound(since, "since")
    until_ts = _bound(until, "until")
    if since_ts is not None:
        clauses.append("ts >= ?")
        params.append(since_ts)
    if until_ts is not None:
        clauses.append("ts <= ?")
        params.append(until_ts)

    offset = 0
    if cursor is not None:
        payload = decode_cursor(cursor, kind="audit")
        offset = payload["o"]

    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM audit_events{where} ORDER BY ts DESC, seq DESC LIMIT ? OFFSET ?",
        (*params, limit + 1, offset),
    ).fetchall()
    has_more = len(rows) > limit
    items = [event_from_row(row) for row in rows[:limit]]
    next_cursor = (
        encode_cursor({"t": "audit", "o": offset + len(items)}) if has_more else None
    )
    return {"items": items, "next_cursor": next_cursor, "has_more": has_more}


# Kept for callers that store an event payload as JSON text.
def decode_event(text: str) -> dict[str, Any]:
    return from_json(text)


__all__ = ["write_event", "query_events", "event_from_row", "decode_event"]
