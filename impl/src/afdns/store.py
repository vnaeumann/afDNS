"""SQLite storage for the afDNS reference registry.

One database per process in WAL mode with ``busy_timeout=5000``. A single
writer connection is serialized by a re-entrant lock; file databases also get
one query-only connection per reading thread. A production root would use a
write leader with a replication log.

Private keys and bearer tokens are stored in plaintext. That is dev-only key
custody: the reference root has to sign without an HSM, and the spec's
production requirement is an HSM or managed KMS.
"""

from __future__ import annotations

import base64
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from typing import Any, Iterator

from .errors import AfdnsError

SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs (
    org_id      TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    dns_name    TEXT,
    status      TEXT NOT NULL DEFAULT 'active',
    token       TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL,
    delisted_at TEXT,
    reason_code TEXT
);

CREATE TABLE IF NOT EXISTS org_keys (
    kid         TEXT PRIMARY KEY,
    org_id      TEXT NOT NULL,
    alg         TEXT NOT NULL DEFAULT 'EdDSA',
    private_pem TEXT NOT NULL,
    public_jwk  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active',
    created_at  TEXT NOT NULL,
    revoked_at  TEXT
);
CREATE INDEX IF NOT EXISTS org_keys_org ON org_keys(org_id, status);

CREATE TABLE IF NOT EXISTS root_keys (
    kid         TEXT PRIMARY KEY,
    purpose     TEXT NOT NULL DEFAULT 'root',
    alg         TEXT NOT NULL DEFAULT 'EdDSA',
    private_pem TEXT NOT NULL,
    public_jwk  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active',
    created_at  TEXT NOT NULL,
    revoked_at  TEXT
);

CREATE TABLE IF NOT EXISTS agents (
    org_id         TEXT NOT NULL,
    agent_id       TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'active',
    current_digest TEXT,
    visibility     TEXT,
    service_type   TEXT,
    kid            TEXT,
    updated_at     TEXT,
    expires_at     TEXT,
    expires_ts     INTEGER,
    PRIMARY KEY (org_id, agent_id)
);

CREATE TABLE IF NOT EXISTS manifests (
    digest        TEXT PRIMARY KEY,
    org_id        TEXT NOT NULL,
    agent_id      TEXT NOT NULL,
    envelope      TEXT NOT NULL,
    manifest      TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'active',
    kid           TEXT NOT NULL,
    visibility    TEXT NOT NULL,
    service_type  TEXT NOT NULL,
    display_name  TEXT NOT NULL,
    description   TEXT NOT NULL,
    protocols     TEXT NOT NULL,
    capabilities  TEXT NOT NULL,
    price_amount  REAL,
    price_mode    TEXT,
    search_text   TEXT NOT NULL,
    issued_at     TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    expires_ts    INTEGER NOT NULL,
    published_at  TEXT NOT NULL,
    published_ts  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS manifests_agent ON manifests(org_id, agent_id, status);
CREATE INDEX IF NOT EXISTS manifests_status ON manifests(status, expires_ts);

CREATE TABLE IF NOT EXISTS agent_peers (
    seller_org TEXT NOT NULL,
    buyer_org  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (seller_org, buyer_org)
);

CREATE TABLE IF NOT EXISTS memos (
    memo_id      TEXT PRIMARY KEY,
    buyer_org    TEXT NOT NULL,
    buyer_agent  TEXT NOT NULL,
    seller_org   TEXT NOT NULL,
    seller_agent TEXT NOT NULL,
    state        TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    created_ts   INTEGER NOT NULL,
    expires_at   TEXT NOT NULL,
    expires_ts   INTEGER NOT NULL,
    updated_at   TEXT NOT NULL,
    grant_id     TEXT,
    memo         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS memos_buyer ON memos(buyer_org, created_ts);
CREATE INDEX IF NOT EXISTS memos_seller ON memos(seller_org, created_ts);
CREATE INDEX IF NOT EXISTS memos_buyer_order ON memos(buyer_org, created_ts DESC, memo_id DESC);
CREATE INDEX IF NOT EXISTS memos_seller_order ON memos(seller_org, created_ts DESC, memo_id DESC);
CREATE INDEX IF NOT EXISTS memos_state ON memos(state, expires_ts);

CREATE TABLE IF NOT EXISTS memo_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    memo_id     TEXT NOT NULL,
    from_state  TEXT,
    to_state    TEXT NOT NULL,
    actor_org   TEXT,
    action      TEXT NOT NULL,
    reason_code TEXT,
    created_at  TEXT NOT NULL,
    created_ts  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS memo_events_memo ON memo_events(memo_id, id);

CREATE TABLE IF NOT EXISTS grants (
    grant_id    TEXT PRIMARY KEY,
    jti         TEXT NOT NULL UNIQUE,
    memo_id     TEXT NOT NULL,
    buyer_org   TEXT NOT NULL,
    seller_org  TEXT NOT NULL,
    agent_id    TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'issued',
    iat         INTEGER NOT NULL,
    exp         INTEGER NOT NULL,
    issued_at   TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    claims      TEXT NOT NULL,
    cnf         TEXT NOT NULL,
    revoked_at  TEXT
);
CREATE INDEX IF NOT EXISTS grants_memo ON grants(memo_id);
CREATE INDEX IF NOT EXISTS grants_buyer ON grants(buyer_org, status);
CREATE INDEX IF NOT EXISTS grants_seller ON grants(seller_org, status);
CREATE INDEX IF NOT EXISTS grants_agent ON grants(seller_org, agent_id, status);

CREATE TABLE IF NOT EXISTS grant_uses (
    jti        TEXT PRIMARY KEY,
    grant_id   TEXT NOT NULL,
    used_at    TEXT NOT NULL,
    used_ts    INTEGER NOT NULL,
    thumbprint TEXT
);

CREATE TABLE IF NOT EXISTS revocations (
    revocation_id TEXT PRIMARY KEY,
    type          TEXT NOT NULL,
    subject       TEXT NOT NULL,
    effective_at  TEXT NOT NULL,
    effective_ts  INTEGER NOT NULL,
    reason_code   TEXT NOT NULL,
    grant_id      TEXT,
    memo_id       TEXT,
    version       INTEGER NOT NULL,
    created_by    TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS revocations_subject ON revocations(type, subject);
CREATE INDEX IF NOT EXISTS revocations_version ON revocations(version);

CREATE TABLE IF NOT EXISTS revocation_versions (
    version    INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      TEXT NOT NULL UNIQUE,
    type          TEXT NOT NULL,
    timestamp     TEXT NOT NULL,
    ts            INTEGER NOT NULL,
    actor_org     TEXT,
    target_org    TEXT,
    agent_id      TEXT,
    memo_id       TEXT,
    grant_id      TEXT,
    user_ref      TEXT,
    decision      TEXT,
    policy_version INTEGER,
    reason_code   TEXT,
    receipt_digest TEXT
);
CREATE INDEX IF NOT EXISTS audit_type ON audit_events(type, ts);
CREATE INDEX IF NOT EXISTS audit_actor ON audit_events(actor_org, ts);
CREATE INDEX IF NOT EXISTS audit_target ON audit_events(target_org, ts);
CREATE INDEX IF NOT EXISTS audit_memo ON audit_events(memo_id, ts);
CREATE INDEX IF NOT EXISTS audit_grant ON audit_events(grant_id, ts);
CREATE INDEX IF NOT EXISTS audit_ts ON audit_events(ts DESC, seq DESC);

CREATE TABLE IF NOT EXISTS idempotency (
    scope        TEXT NOT NULL,
    key          TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    response     TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    created_ts   INTEGER NOT NULL,
    PRIMARY KEY (scope, key)
);
CREATE INDEX IF NOT EXISTS idempotency_created ON idempotency(created_ts);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def to_json(value: Any) -> str:
    """Compact, deterministic JSON for storage (not canonical signed bytes)."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def from_json(text: str | None) -> Any:
    if text is None:
        return None
    return json.loads(text)


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_cursor(cursor: str, *, kind: str) -> dict[str, Any]:
    """Decode an opaque cursor or raise ``invalid_request``."""
    if not isinstance(cursor, str) or not cursor:
        raise AfdnsError("invalid_request", "cursor must be a non-empty string")
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, TypeError):
        raise AfdnsError("invalid_request", "cursor is not valid base64 JSON") from None
    if not isinstance(payload, dict):
        raise AfdnsError("invalid_request", "cursor payload must be an object")
    if payload.get("t") not in (None, kind):
        raise AfdnsError("cursor_expired", "cursor belongs to another listing")
    offset = payload.get("o")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise AfdnsError("invalid_request", "cursor offset is invalid")
    return payload


class Store:
    """One SQLite connection, WAL, serialized writes."""

    def __init__(self, db_path: str | Path) -> None:
        path = str(db_path)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.lock = RLock()
        self._local = threading.local()
        self._conn = sqlite3.connect(
            path, check_same_thread=False, isolation_level=None, timeout=5.0
        )
        self._conn.row_factory = sqlite3.Row
        with self.lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)

    @property
    def conn(self) -> sqlite3.Connection:
        return self._conn

    @property
    def is_memory(self) -> bool:
        return self.path == ":memory:"

    def read_conn(self) -> sqlite3.Connection:
        """A thread-local read-only connection.

        WAL allows concurrent readers. The main connection is still the only
        writer, serialized by ``tx``. ``:memory:`` databases cannot be shared
        across connections, so callers fall back to the main connection and
        the registry lock.
        """
        if self.is_memory:
            return self._conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                self.path, check_same_thread=False, isolation_level=None, timeout=5.0
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA query_only=ON")
            self._local.conn = conn
        return conn

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Serialized write transaction. Do not nest."""
        with self.lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.rollback()
                raise
            else:
                self._conn.commit()

    def get_meta(self, key: str) -> str | None:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def close(self) -> None:
        with self.lock:
            local = getattr(self._local, "conn", None)
            if local is not None and local is not self._conn:
                local.close()
                self._local.conn = None
            self._conn.close()


__all__ = ["Store", "SCHEMA", "encode_cursor", "decode_cursor", "to_json", "from_json"]
