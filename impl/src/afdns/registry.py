"""The afDNS registry service.

`Registry` is the only service the MCP and HTTP layers call. It owns the SQLite
database, validation, signing, the memo state machine, grant issuance and
verification, revocation, and audit.

Dev key custody: organization and root private keys are stored in the SQLite
file. That is explicitly not production key custody; the spec requires an HSM or
managed KMS for a real root.
"""

from __future__ import annotations

import copy
import hmac
import secrets
import sqlite3
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from . import (
    audit as audit_mod,
    canonical,
    crypto,
    grant as grant_mod,
    ids,
    memo as memo_mod,
    revocation as revocation_mod,
    timeutil,
    validation,
)
from .errors import (
    AfdnsError,
    Conflict,
    Forbidden,
    Gone,
    InternalError,
    NotFound,
    Unauthorized,
)
from .store import Store, decode_cursor, encode_cursor, from_json, to_json

MANIFEST_TYP = "afdns-manifest+jws"
MEMO_TYP = "afdns-memo+jws"
SUPPORTED_PROTOCOLS = frozenset({"a2a", "mcp", "ard", "http"})
SERVICE_TYPES = frozenset({"agent", "tool", "model", "workflow"})
VISIBILITIES = frozenset({"public", "approved-peers", "private"})
PAGE_TTL_MS = 30000
POINTER_TTL_MS = 60000
IDEMPOTENCY_TTL_SECONDS = 24 * 60 * 60


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _check_limit(limit: Any, *, maximum: int = 100) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= maximum:
        raise AfdnsError(
            "invalid_request", f"limit must be an integer from 1 to {maximum}"
        )
    return limit


def _blank(value: Any) -> Any:
    """Treat an all-whitespace optional string as absent."""
    return None if isinstance(value, str) and not value.strip() else value


class Registry:
    def __init__(
        self,
        db_path,
        *,
        issuer: str = "https://afdns.local",
        clock: Callable[[], datetime] | None = None,
        admin_token: str | None = None,
    ) -> None:
        self.issuer = issuer.rstrip("/")
        self.admin_token = admin_token
        self.db_path = str(db_path)
        self._clock = clock or timeutil.now
        self._store = Store(db_path)
        self._lock = self._store.lock
        self._revocation_cache: tuple[int, float, dict] | None = None
        with self._store.tx() as conn:
            if self._store.get_meta("index_version") is None:
                self._store.set_meta(conn, "index_version", ids.new_id("idx"))
            if self._store.get_meta("schema_version") is None:
                self._store.set_meta(conn, "schema_version", "0.1.0")

    # ------------------------------------------------------------------
    # clock, keys, and audit plumbing
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        value = self._clock()
        if isinstance(value, datetime):
            return _utc(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return timeutil.from_unix(value)
        raise TypeError("clock must return a datetime")

    @contextmanager
    def _read_conn(self):
        """Read connection: concurrent readers on file DBs, lock on :memory:."""
        if self._store.is_memory:
            with self._lock:
                yield self._store.conn
        else:
            yield self._store.read_conn()

    def _audit(self, conn: sqlite3.Connection, type: str, *, now: datetime, **fields: Any) -> dict:
        return audit_mod.write_event(conn, type=type, now=now, **fields)

    def _index_version(self, conn: sqlite3.Connection | None = None) -> str:
        conn = conn or self._store.conn
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'index_version'"
        ).fetchone()
        return row["value"] if row else "idx_0"

    def _bump_index(self, conn: sqlite3.Connection) -> str:
        value = ids.new_id("idx")
        self._store.set_meta(conn, "index_version", value)
        return value

    def _new_root_key(self, conn: sqlite3.Connection, now: datetime) -> sqlite3.Row:
        private_pem, public_jwk = crypto.generate_key()
        kid = public_jwk["kid"]
        conn.execute(
            "INSERT INTO root_keys(kid, purpose, alg, private_pem, public_jwk,"
            " status, created_at) VALUES(?,?,?,?,?,?,?)",
            (kid, "root", "EdDSA", private_pem, to_json(public_jwk), "active",
             timeutil.rfc3339(now)),
        )
        self._audit(conn, "root_key.created", now=now, decision="create")
        return conn.execute("SELECT * FROM root_keys WHERE kid = ?", (kid,)).fetchone()

    def _ensure_root_key(self, conn: sqlite3.Connection) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM root_keys WHERE status = 'active'"
            " ORDER BY created_at DESC, kid DESC LIMIT 1"
        ).fetchone()
        if row is None:
            row = self._new_root_key(conn, self._now())
        return row

    def create_root_key(self) -> str:
        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                existing = conn.execute(
                    "SELECT kid FROM root_keys WHERE status = 'active' LIMIT 1"
                ).fetchone()
                if existing is not None:
                    raise Conflict(message="an active root key already exists")
                return self._new_root_key(conn, now)["kid"]

    def _active_org_key(self, conn: sqlite3.Connection, org_id: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM org_keys WHERE org_id = ? AND status = 'active'"
            " ORDER BY created_at DESC, kid DESC LIMIT 1",
            (org_id,),
        ).fetchone()
        if row is None:
            raise InternalError(
                message="organization has no active signing key",
                details={"org_id": org_id},
            )
        return row

    def _sign(self, conn: sqlite3.Connection, org_id: str, obj: Any, typ: str) -> dict:
        key = self._active_org_key(conn, org_id)
        jws = crypto.sign_jws(canonical.canonical_bytes(obj), key["private_pem"], key["kid"], typ)
        return {"alg": "EdDSA", "kid": key["kid"], "jws": jws}

    # ------------------------------------------------------------------
    # organizations and keys
    # ------------------------------------------------------------------

    def _org_row(
        self, conn: sqlite3.Connection, org_id: str, *, active: bool = True
    ) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM orgs WHERE org_id = ?", (org_id,)).fetchone()
        if row is None:
            raise NotFound(message="organization not found", details={"org_id": org_id})
        if active and row["status"] != "active":
            raise Forbidden(
                message="organization is not active", details={"org_id": org_id}
            )
        return row

    def _org_record(self, conn: sqlite3.Connection, org_id: str) -> dict[str, Any]:
        row = self._org_row(conn, org_id, active=False)
        keys = conn.execute(
            "SELECT kid, status, alg, created_at, revoked_at FROM org_keys"
            " WHERE org_id = ? ORDER BY created_at, kid",
            (org_id,),
        ).fetchall()
        return {
            "org_id": row["org_id"],
            "name": row["name"],
            "dns_name": row["dns_name"],
            "status": row["status"],
            "created_at": row["created_at"],
            "delisted_at": row["delisted_at"],
            "reason_code": row["reason_code"],
            "keys": [
                {
                    "kid": key["kid"],
                    "status": key["status"],
                    "alg": key["alg"],
                    "created_at": key["created_at"],
                    "revoked_at": key["revoked_at"],
                }
                for key in keys
            ],
        }

    def admit_org(
        self, name, *, dns_name=None, token=None
    ) -> dict:
        if not isinstance(name, str) or not 1 <= len(name) <= 120:
            raise AfdnsError("invalid_request", "name must be 1-120 characters")
        if dns_name is not None and (
            not isinstance(dns_name, str) or not 1 <= len(dns_name) <= 253
        ):
            raise AfdnsError("invalid_request", "dns_name must be 1-253 characters")
        if token is not None and (
            not isinstance(token, str) or not 1 <= len(token) <= 256
        ):
            raise AfdnsError("invalid_request", "token must be 1-256 characters")

        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                if token is None:
                    token = "afdns_" + secrets.token_urlsafe(32)
                if conn.execute("SELECT 1 FROM orgs WHERE token = ?", (token,)).fetchone():
                    raise Conflict(message="bearer token is already in use")
                org_id = ids.new_id("org")
                private_pem, public_jwk = crypto.generate_key()
                conn.execute(
                    "INSERT INTO orgs(org_id, name, dns_name, status, token, created_at)"
                    " VALUES(?,?,?,?,?,?)",
                    (org_id, name, dns_name, "active", token, timeutil.rfc3339(now)),
                )
                conn.execute(
                    "INSERT INTO org_keys(kid, org_id, alg, private_pem, public_jwk,"
                    " status, created_at) VALUES(?,?,?,?,?,?,?)",
                    (public_jwk["kid"], org_id, "EdDSA", private_pem,
                     to_json(public_jwk), "active", timeutil.rfc3339(now)),
                )
                self._audit(
                    conn, "org.admitted", now=now, target_org=org_id, decision="admit"
                )
                record = self._org_record(conn, org_id)
                record["token"] = token
                return record

    def ping(self) -> bool:
        """Readiness probe: a real read from the configured database."""
        with self._read_conn() as conn:
            conn.execute("SELECT 1").fetchone()
        return True

    def get_org(self, org_id) -> dict:
        with self._lock:
            return self._org_record(self._store.conn, org_id)

    def list_orgs(self) -> list[dict]:
        with self._lock:
            rows = self._store.conn.execute(
                "SELECT org_id, name, dns_name, status, created_at, delisted_at,"
                " reason_code FROM orgs ORDER BY created_at, org_id"
            ).fetchall()
            return [dict(row) for row in rows]

    def resolve_token(self, token) -> str:
        if not isinstance(token, str) or not token:
            raise Unauthorized(message="missing bearer token")
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT org_id, status FROM orgs WHERE token = ?", (token,)
            ).fetchone()
            if row is None:
                raise Unauthorized(message="unknown bearer token")
            if row["status"] != "active":
                raise Unauthorized(
                    message="organization is not active", details={"org_id": row["org_id"]}
                )
            return row["org_id"]

    def jwks(self) -> dict:
        with self._read_conn() as conn:
            keys: list[dict[str, Any]] = []
            for row in conn.execute(
                "SELECT public_jwk FROM root_keys WHERE status = 'active'"
                " ORDER BY created_at, kid"
            ).fetchall():
                jwk = from_json(row["public_jwk"])
                jwk["use"] = "sig"
                jwk["alg"] = "EdDSA"
                keys.append(jwk)
            for row in conn.execute(
                "SELECT public_jwk FROM org_keys WHERE status = 'active'"
                " ORDER BY org_id, created_at, kid"
            ).fetchall():
                jwk = from_json(row["public_jwk"])
                jwk["use"] = "sig"
                jwk["alg"] = "EdDSA"
                keys.append(jwk)
            return {"keys": keys}

    # ------------------------------------------------------------------
    # manifests and discovery
    # ------------------------------------------------------------------

    def publish_manifest(self, org_id, manifest, *, sign=True) -> dict:
        with self._lock:
            now = self._now()
            if not isinstance(manifest, Mapping):
                raise AfdnsError("invalid_request", "manifest must be an object")
            raw = dict(manifest)
            if "manifest" in raw and "signature" in raw:
                inner = raw.get("manifest")
                signature = raw.get("signature")
                if not isinstance(inner, Mapping) or not isinstance(signature, Mapping):
                    raise AfdnsError(
                        "invalid_request", "manifest envelope must hold an object and a signature"
                    )
                inner = dict(inner)
            else:
                inner = raw
                signature = None

            validation.validate_manifest(inner)
            if inner["org_id"] != org_id:
                raise Forbidden(
                    message="manifest org_id does not match the authenticated organization"
                )
            if inner["visibility"] not in VISIBILITIES:
                raise AfdnsError("invalid_request", "invalid visibility")
            try:
                issued_at = timeutil.parse_rfc3339(inner["issued_at"])
                expires_at = timeutil.parse_rfc3339(inner["expires_at"])
            except ValueError as exc:
                raise AfdnsError("invalid_request", str(exc)) from None
            if expires_at <= now:
                raise AfdnsError(
                    "invalid_request",
                    "manifest expires_at must be in the future",
                    details={"field": "expires_at"},
                )
            try:
                digest = canonical.digest(inner)
                manifest_text = canonical.canonical_json(inner)
            except (ValueError, TypeError) as exc:
                raise AfdnsError(
                    "invalid_request", f"manifest cannot be canonicalized: {exc}"
                ) from None

            with self._store.tx() as conn:
                self._org_row(conn, org_id)
                existing = conn.execute(
                    "SELECT * FROM manifests WHERE digest = ?", (digest,)
                ).fetchone()
                if existing is not None:
                    if existing["org_id"] != inner["org_id"] or existing["agent_id"] != inner["agent_id"]:
                        raise Conflict(message="digest is already indexed for another agent")
                    if existing["status"] != "active":
                        raise Gone("revoked", "manifest is revoked")
                    return {
                        "manifest": from_json(existing["envelope"]),
                        "digest": digest,
                        "agent_ref": ids.build_agent_ref(
                            existing["org_id"], existing["agent_id"]
                        ),
                    }

                if signature is None:
                    if not sign:
                        raise AfdnsError(
                            "invalid_request",
                            "an unsigned manifest cannot be indexed; sign it or use sign=True",
                        )
                    key = self._active_org_key(conn, org_id)
                    kid = key["kid"]
                    jws = crypto.sign_jws(
                        canonical.canonical_bytes(inner),
                        key["private_pem"],
                        kid,
                        MANIFEST_TYP,
                    )
                else:
                    kid = signature.get("kid")
                    jws = signature.get("jws")
                    if signature.get("alg") != "EdDSA" or not isinstance(kid, str) or not isinstance(jws, str):
                        raise AfdnsError("invalid_signature", "signature is malformed")
                    key = conn.execute(
                        "SELECT * FROM org_keys WHERE kid = ? AND org_id = ?",
                        (kid, org_id),
                    ).fetchone()
                    if key is None:
                        raise AfdnsError(
                            "invalid_signature", "signature kid is unknown for this organization"
                        )
                    if key["status"] != "active":
                        raise Gone("revoked", "manifest signing key is revoked")
                    payload = crypto.verify_jws(
                        jws, from_json(key["public_jwk"])
                    )
                    if payload != canonical.canonical_bytes(inner):
                        raise AfdnsError(
                            "invalid_signature",
                            "signature does not cover the canonical manifest",
                        )

                agent = conn.execute(
                    "SELECT * FROM agents WHERE org_id = ? AND agent_id = ?",
                    (inner["org_id"], inner["agent_id"]),
                ).fetchone()
                if agent is not None and agent["status"] != "active":
                    raise Gone(
                        "revoked",
                        "agent is withdrawn; publish under a new agent_id",
                    )
                if revocation_mod.find(
                    conn, org_id=inner["org_id"], agent_id=inner["agent_id"]
                ) is not None:
                    raise Gone("revoked", "agent is revoked")
                previous = agent["current_digest"] if agent else None
                if previous is not None and previous != digest:
                    old = conn.execute(
                        "SELECT status FROM manifests WHERE digest = ?", (previous,)
                    ).fetchone()
                    if old is not None and old["status"] != "active":
                        raise Gone("revoked", "agent pointer is revoked")

                envelope = {
                    "manifest": inner,
                    "signature": {"alg": "EdDSA", "kid": kid, "jws": jws},
                }
                protocols = [entry["type"] for entry in inner["protocols"]]
                capability_ids = [entry["id"] for entry in inner["capabilities"]]
                capability_names = [
                    entry.get("name", "") for entry in inner["capabilities"]
                ]
                price = inner.get("price")
                price_amount = price.get("amount") if isinstance(price, dict) else None
                if isinstance(price_amount, float) and price_amount.is_integer():
                    price_amount = int(price_amount)
                price_mode = price.get("mode") if isinstance(price, dict) else None
                search_text = " ".join(
                    [
                        inner["display_name"],
                        inner["description"],
                        *capability_ids,
                        *capability_names,
                    ]
                ).lower()
                expires_ts = timeutil.unix_seconds(expires_at)
                published_at = timeutil.rfc3339(now)
                conn.execute(
                    "INSERT INTO manifests(digest, org_id, agent_id, envelope, manifest,"
                    " status, kid, visibility, service_type, display_name, description,"
                    " protocols, capabilities, price_amount, price_mode, search_text,"
                    " issued_at, expires_at, expires_ts, published_at, published_ts)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        digest,
                        inner["org_id"],
                        inner["agent_id"],
                        to_json(envelope),
                        manifest_text,
                        "active",
                        kid,
                        inner["visibility"],
                        inner["service_type"],
                        inner["display_name"],
                        inner["description"],
                        to_json(protocols),
                        to_json(capability_ids),
                        price_amount,
                        price_mode,
                        search_text,
                        inner["issued_at"],
                        inner["expires_at"],
                        expires_ts,
                        published_at,
                        timeutil.unix_seconds(now),
                    ),
                )
                if agent is None:
                    conn.execute(
                        "INSERT INTO agents(org_id, agent_id, status, current_digest,"
                        " visibility, service_type, kid, updated_at, expires_at, expires_ts)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (
                            inner["org_id"],
                            inner["agent_id"],
                            "active",
                            digest,
                            inner["visibility"],
                            inner["service_type"],
                            kid,
                            published_at,
                            inner["expires_at"],
                            expires_ts,
                        ),
                    )
                else:
                    conn.execute(
                        "UPDATE agents SET status = 'active', current_digest = ?,"
                        " visibility = ?, service_type = ?, kid = ?, updated_at = ?,"
                        " expires_at = ?, expires_ts = ?"
                        " WHERE org_id = ? AND agent_id = ?",
                        (
                            digest,
                            inner["visibility"],
                            inner["service_type"],
                            kid,
                            published_at,
                            inner["expires_at"],
                            expires_ts,
                            inner["org_id"],
                            inner["agent_id"],
                        ),
                    )
                self._bump_index(conn)
                event_type = (
                    "manifest.updated"
                    if previous is not None and previous != digest
                    else "manifest.published"
                )
                self._audit(
                    conn,
                    event_type,
                    now=now,
                    actor_org=org_id,
                    target_org=org_id,
                    agent_id=inner["agent_id"],
                    decision="publish",
                )
                return {
                    "manifest": envelope,
                    "digest": digest,
                    "agent_ref": ids.build_agent_ref(org_id, inner["agent_id"]),
                }

    def get_manifest(self, digest, *, viewer_org=None) -> dict:
        with self._read_conn() as conn:
            row = conn.execute(
                "SELECT * FROM manifests WHERE digest = ?", (digest,)
            ).fetchone()
            if row is None:
                raise NotFound(message="manifest not found", details={"digest": digest})
            if row["status"] != "active":
                raise Gone("revoked", "manifest is revoked")
            org = conn.execute(
                "SELECT status FROM orgs WHERE org_id = ?", (row["org_id"],)
            ).fetchone()
            key = conn.execute(
                "SELECT status FROM org_keys WHERE kid = ?", (row["kid"],)
            ).fetchone()
            agent = conn.execute(
                "SELECT status FROM agents WHERE org_id = ? AND agent_id = ?",
                (row["org_id"], row["agent_id"]),
            ).fetchone()
            revoked = revocation_mod.find(
                conn,
                org_id=row["org_id"],
                agent_id=row["agent_id"],
                kid=row["kid"],
            )
            if (
                org is None
                or org["status"] != "active"
                or key is None
                or key["status"] != "active"
                or agent is None
                or agent["status"] != "active"
                or revoked is not None
            ):
                raise Gone("revoked", "manifest is revoked")
            if row["expires_ts"] <= timeutil.unix_seconds(self._now()):
                raise AfdnsError("stale_manifest", "manifest is expired")
            if not self._visible(
                conn,
                org_id=row["org_id"],
                visibility=row["visibility"],
                viewer_org=viewer_org,
            ):
                raise NotFound(message="manifest not found", details={"digest": digest})
            return from_json(row["envelope"])

    def _visible(
        self,
        conn: sqlite3.Connection,
        *,
        org_id: str,
        visibility: str,
        viewer_org: str | None,
    ) -> bool:
        if visibility == "public":
            return True
        if viewer_org is None:
            return False
        if viewer_org == org_id:
            return True
        if visibility == "approved-peers":
            return (
                conn.execute(
                    "SELECT 1 FROM agent_peers WHERE seller_org = ? AND buyer_org = ?",
                    (org_id, viewer_org),
                ).fetchone()
                is not None
            )
        return False

    def resolve_agent(self, agent_ref, *, protocol=None, viewer_org=None) -> dict:
        org_id, agent_id = ids.parse_agent_ref(agent_ref)
        protocol = _blank(protocol)
        if protocol is not None and protocol not in SUPPORTED_PROTOCOLS:
            raise AfdnsError("invalid_request", "unsupported protocol filter")
        with self._read_conn() as conn:
            now = self._now()
            agent = conn.execute(
                "SELECT * FROM agents WHERE org_id = ? AND agent_id = ?",
                (org_id, agent_id),
            ).fetchone()
            if agent is None or agent["current_digest"] is None:
                raise NotFound(message="agent not found")
            manifest_row = conn.execute(
                "SELECT * FROM manifests WHERE digest = ?", (agent["current_digest"],)
            ).fetchone()
            if manifest_row is None:
                raise NotFound(message="agent manifest not found")
            if agent["status"] != "active" or manifest_row["status"] != "active":
                raise Gone("revoked", "agent is not active")
            if not self._visible(
                conn,
                org_id=org_id,
                visibility=manifest_row["visibility"],
                viewer_org=viewer_org,
            ):
                raise NotFound(message="agent not found")
            org = conn.execute(
                "SELECT status FROM orgs WHERE org_id = ?", (org_id,)
            ).fetchone()
            key = conn.execute(
                "SELECT status FROM org_keys WHERE kid = ?", (manifest_row["kid"],)
            ).fetchone()
            revoked = revocation_mod.find(
                conn, org_id=org_id, agent_id=agent_id, kid=manifest_row["kid"]
            )
            if (
                org is None
                or org["status"] != "active"
                or key is None
                or key["status"] != "active"
                or revoked is not None
            ):
                raise Gone("revoked", "agent is revoked")
            if manifest_row["expires_ts"] <= timeutil.unix_seconds(now):
                raise AfdnsError("stale_manifest", "manifest is expired; re-resolve")
            envelope = from_json(manifest_row["envelope"])
            if protocol is not None:
                entries = [
                    entry
                    for entry in envelope["manifest"]["protocols"]
                    if entry.get("type") == protocol
                ]
                if not entries:
                    raise NotFound(message="agent does not expose the requested protocol")
                filtered = dict(envelope["manifest"])
                filtered["protocols"] = entries
                envelope = {"manifest": filtered, "signature": envelope["signature"]}
            return {
                "agent_ref": ids.build_agent_ref(org_id, agent_id),
                "digest": manifest_row["digest"],
                "manifest": envelope,
                "pointer_ttl_ms": POINTER_TTL_MS,
                "revocation_status": "active",
                "resolved_at": timeutil.rfc3339(now),
            }

    def search_agents(
        self,
        *,
        query=None,
        capability=None,
        protocol=None,
        service_type=None,
        org_id=None,
        max_price_uap=None,
        cursor=None,
        limit=20,
        viewer_org=None,
    ) -> dict:
        limit = _check_limit(limit)
        query, capability, protocol = _blank(query), _blank(capability), _blank(protocol)
        service_type, org_id = _blank(service_type), _blank(org_id)
        if query is not None and (
            not isinstance(query, str) or not 1 <= len(query.strip()) <= 500
        ):
            raise AfdnsError("invalid_request", "query must be 1-500 characters")
        if capability is not None and (
            not isinstance(capability, str) or not 1 <= len(capability) <= 120
        ):
            raise AfdnsError("invalid_request", "capability must be 1-120 characters")
        if protocol is not None and protocol not in SUPPORTED_PROTOCOLS:
            raise AfdnsError("invalid_request", "unsupported protocol filter")
        if service_type is not None and service_type not in SERVICE_TYPES:
            raise AfdnsError("invalid_request", "unsupported service_type filter")
        if org_id is not None and not ids.is_valid_id(org_id, "org"):
            raise AfdnsError("invalid_request", "invalid org_id filter")
        if max_price_uap is not None and (
            isinstance(max_price_uap, bool)
            or not isinstance(max_price_uap, (int, float))
            or max_price_uap < 0
        ):
            raise AfdnsError("invalid_request", "max_price_uap must be non-negative")

        with self._read_conn() as conn:
            now = self._now()
            index_version = self._index_version(conn)
            offset = 0
            if cursor is not None:
                payload = decode_cursor(cursor, kind="search")
                if "v" not in payload:
                    raise AfdnsError("invalid_request", "search cursor lacks an index version")
                if payload["v"] != index_version:
                    raise AfdnsError(
                        "cursor_expired", "the search index changed; restart pagination"
                    )
                offset = payload["o"]

            viewer = viewer_org or ""
            params: dict[str, Any] = {
                "now": timeutil.unix_seconds(now),
                "viewer": viewer,
            }
            clauses = [
                "a.status = 'active'",
                "m.status = 'active'",
                "o.status = 'active'",
                "m.expires_ts > :now",
                "EXISTS (SELECT 1 FROM org_keys k WHERE k.kid = m.kid AND k.status = 'active')",
                "NOT EXISTS (SELECT 1 FROM revocations r WHERE"
                " (r.type = 'agent' AND r.subject = a.org_id || ':' || a.agent_id)"
                " OR (r.type = 'org' AND r.subject = a.org_id)"
                " OR (r.type = 'key' AND r.subject = m.kid))",
                "("
                " m.visibility = 'public'"
                " OR m.org_id = :viewer"
                " OR (m.visibility = 'approved-peers' AND EXISTS ("
                "   SELECT 1 FROM agent_peers p"
                "   WHERE p.seller_org = m.org_id AND p.buyer_org = :viewer))"
                ")",
            ]
            if query is not None:
                params["q"] = query.strip().lower()
                clauses.append("instr(m.search_text, :q) > 0")
            if capability is not None:
                params["cap"] = capability
                clauses.append(
                    "EXISTS (SELECT 1 FROM json_each(m.capabilities) je"
                    " WHERE je.value = :cap)"
                )
            if protocol is not None:
                params["proto"] = protocol
                clauses.append(
                    "EXISTS (SELECT 1 FROM json_each(m.protocols) je"
                    " WHERE je.value = :proto)"
                )
            if service_type is not None:
                params["stype"] = service_type
                clauses.append("m.service_type = :stype")
            if org_id is not None:
                params["org"] = org_id
                clauses.append("m.org_id = :org")
            if max_price_uap is not None:
                params["max_price"] = max_price_uap
                clauses.append("(m.price_amount IS NULL OR m.price_amount <= :max_price)")

            rank = (
                "CASE WHEN :q IS NULL THEN 0 "
                "WHEN instr(lower(m.search_text), :q) = 1 THEN 0 ELSE 1 END"
                if query is not None
                else "CASE WHEN :q IS NULL THEN 0 ELSE 0 END"
            )
            if query is None:
                params["q"] = None
            sql = (
                "SELECT m.digest, m.org_id, m.agent_id, m.display_name, m.description,"
                " m.service_type, m.visibility, m.protocols, m.price_amount,"
                " m.price_mode, m.published_at"
                " FROM agents a"
                " JOIN manifests m ON m.digest = a.current_digest"
                " JOIN orgs o ON o.org_id = a.org_id"
                " WHERE "
                + " AND ".join(clauses)
                + f" ORDER BY {rank}, m.org_id, m.agent_id LIMIT :limit OFFSET :offset"
            )
            params["limit"] = limit + 1
            params["offset"] = offset
            rows = conn.execute(sql, params).fetchall()
            has_more = len(rows) > limit
            page_rows = rows[:limit]
            items = []
            for row in page_rows:
                item: dict[str, Any] = {
                    "agent_ref": ids.build_agent_ref(row["org_id"], row["agent_id"]),
                    "org_id": row["org_id"],
                    "agent_id": row["agent_id"],
                    "display_name": row["display_name"],
                    "description": row["description"],
                    "service_type": row["service_type"],
                    "protocols": from_json(row["protocols"]),
                    "digest": row["digest"],
                    "updated_at": row["published_at"],
                    "ttl_ms": PAGE_TTL_MS,
                }
                if row["price_amount"] is not None:
                    amount = row["price_amount"]
                    if isinstance(amount, float) and amount.is_integer():
                        amount = int(amount)
                    item["price"] = {
                        "unit": "UAP",
                        "amount": amount,
                        "mode": row["price_mode"],
                    }
                items.append(item)
            next_cursor = (
                encode_cursor(
                    {"t": "search", "o": offset + len(items), "v": index_version}
                )
                if has_more
                else None
            )
            return {
                "items": items,
                "next_cursor": next_cursor,
                "has_more": has_more,
                "index_version": index_version,
                "ttlMs": PAGE_TTL_MS,
                "cacheScope": "public"
                if all(row["visibility"] == "public" for row in page_rows)
                else "private",
            }

    def _agent_record(self, row: sqlite3.Row) -> dict:
        return {
            "org_id": row["org_id"],
            "agent_id": row["agent_id"],
            "agent_ref": ids.build_agent_ref(row["org_id"], row["agent_id"]),
            "status": row["status"],
            "current_digest": row["current_digest"],
            "visibility": row["visibility"],
            "service_type": row["service_type"],
            "updated_at": row["updated_at"],
            "expires_at": row["expires_at"],
        }

    def withdraw_agent(self, org_id, agent_id, reason_code="agent_withdrawn") -> dict:
        if reason_code not in revocation_mod.REASON_CODES:
            raise AfdnsError("invalid_request", "unknown reason_code")
        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                self._org_row(conn, org_id)
                agent = conn.execute(
                    "SELECT * FROM agents WHERE org_id = ? AND agent_id = ?",
                    (org_id, agent_id),
                ).fetchone()
                if agent is None:
                    raise NotFound(message="agent not found")
                if agent["status"] == "withdrawn":
                    return self._agent_record(agent)
                conn.execute(
                    "UPDATE agents SET status = 'withdrawn', updated_at = ?"
                    " WHERE org_id = ? AND agent_id = ?",
                    (timeutil.rfc3339(now), org_id, agent_id),
                )
                conn.execute(
                    "UPDATE manifests SET status = 'revoked'"
                    " WHERE org_id = ? AND agent_id = ?",
                    (org_id, agent_id),
                )
                self._add_revocation(
                    conn,
                    type="agent",
                    subject=f"{org_id}:{agent_id}",
                    reason_code=reason_code,
                    now=now,
                    created_by=org_id,
                    target_org=org_id,
                    agent_id=agent_id,
                )
                for grant_row in conn.execute(
                    "SELECT grant_id, memo_id, buyer_org FROM grants"
                    " WHERE seller_org = ? AND agent_id = ?"
                    " AND status IN ('issued', 'active')",
                    (org_id, agent_id),
                ).fetchall():
                    self._add_revocation(
                        conn,
                        type="grant",
                        subject=grant_row["grant_id"],
                        reason_code=reason_code,
                        now=now,
                        grant_id=grant_row["grant_id"],
                        memo_id=grant_row["memo_id"],
                        created_by=org_id,
                        target_org=grant_row["buyer_org"],
                        agent_id=agent_id,
                    )
                    conn.execute(
                        "UPDATE grants SET status = 'revoked', revoked_at = ?"
                        " WHERE grant_id = ?",
                        (timeutil.rfc3339(now), grant_row["grant_id"]),
                    )
                self._bump_index(conn)
                self._audit(
                    conn,
                    "agent.withdrawn",
                    now=now,
                    actor_org=org_id,
                    target_org=org_id,
                    agent_id=agent_id,
                    decision="withdraw",
                    reason_code=reason_code,
                )
                updated = conn.execute(
                    "SELECT * FROM agents WHERE org_id = ? AND agent_id = ?",
                    (org_id, agent_id),
                ).fetchone()
                return self._agent_record(updated)

    # ------------------------------------------------------------------
    # revocation
    # ------------------------------------------------------------------

    def _add_revocation(
        self,
        conn: sqlite3.Connection,
        *,
        type: str,
        subject: str,
        reason_code: str,
        now: datetime,
        grant_id: str | None = None,
        memo_id: str | None = None,
        created_by: str | None = None,
        target_org: str | None = None,
        agent_id: str | None = None,
    ) -> dict:
        entry = revocation_mod.new_entry(
            type=type,
            subject=subject,
            now=now,
            reason_code=reason_code,
            grant_id=grant_id,
            memo_id=memo_id,
        )
        version = revocation_mod.current_version(conn) + 1
        conn.execute(
            "INSERT INTO revocation_versions(version, created_at) VALUES(?, ?)",
            (version, timeutil.rfc3339(now)),
        )
        conn.execute(
            "INSERT INTO revocations(revocation_id, type, subject, effective_at,"
            " effective_ts, reason_code, grant_id, memo_id, version, created_by, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                entry["revocation_id"],
                type,
                subject,
                entry["effective_at"],
                timeutil.unix_seconds(now),
                reason_code,
                grant_id,
                memo_id,
                version,
                created_by,
                timeutil.rfc3339(now),
            ),
        )
        self._audit(
            conn,
            "revocation.published",
            now=now,
            actor_org=created_by,
            target_org=target_org,
            agent_id=agent_id,
            memo_id=memo_id,
            grant_id=grant_id,
            decision="revoke",
            reason_code=reason_code,
        )
        return entry

    def revocation_list(self, since=None) -> dict:
        if since is not None and (
            isinstance(since, bool) or not isinstance(since, int) or since < 0
        ):
            raise AfdnsError("invalid_request", "since must be a non-negative integer")
        if since is None:
            with self._read_conn() as conn:
                current = revocation_mod.current_version(conn)
            cached = self._revocation_cache
            if cached is not None and cached[0] == current and time.monotonic() < cached[1]:
                return copy.deepcopy(cached[2])
        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                root = self._ensure_root_key(conn)
                version = revocation_mod.current_version(conn)
                params: list[Any] = []
                query = "SELECT * FROM revocations"
                if since is not None:
                    query += " WHERE version > ?"
                    params.append(since)
                query += " ORDER BY version, revocation_id"
                rows = conn.execute(query, tuple(params)).fetchall()
                if since is not None:
                    version = revocation_mod.current_version(conn)
            entries = [revocation_mod.entry_from_row(row) for row in rows]
            obj = revocation_mod.build_list(entries, version=version, now=now)
            obj["signature"] = revocation_mod.sign_list(
                obj, root["private_pem"], root["kid"]
            )
            if since is None:
                self._revocation_cache = (version, time.monotonic() + 30.0, obj)
            return obj

    def delist_org(self, org_id, reason_code="org_delisted") -> dict:
        if reason_code not in revocation_mod.REASON_CODES:
            raise AfdnsError("invalid_request", "unknown reason_code")
        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                org = self._org_row(conn, org_id, active=False)
                if org["status"] == "delisted":
                    return self._org_record(conn, org_id)
                conn.execute(
                    "UPDATE orgs SET status = 'delisted', delisted_at = ?, reason_code = ?"
                    " WHERE org_id = ?",
                    (timeutil.rfc3339(now), reason_code, org_id),
                )
                self._add_revocation(
                    conn,
                    type="org",
                    subject=org_id,
                    reason_code=reason_code,
                    now=now,
                    target_org=org_id,
                    created_by=None,
                )
                for key in conn.execute(
                    "SELECT kid FROM org_keys WHERE org_id = ? AND status = 'active'",
                    (org_id,),
                ).fetchall():
                    conn.execute(
                        "UPDATE org_keys SET status = 'revoked', revoked_at = ?"
                        " WHERE kid = ?",
                        (timeutil.rfc3339(now), key["kid"]),
                    )
                    self._add_revocation(
                        conn,
                        type="key",
                        subject=key["kid"],
                        reason_code=reason_code,
                        now=now,
                        target_org=org_id,
                        created_by=None,
                    )
                for agent in conn.execute(
                    "SELECT agent_id FROM agents WHERE org_id = ?", (org_id,)
                ).fetchall():
                    self._add_revocation(
                        conn,
                        type="agent",
                        subject=f"{org_id}:{agent['agent_id']}",
                        reason_code=reason_code,
                        now=now,
                        target_org=org_id,
                        agent_id=agent["agent_id"],
                        created_by=None,
                    )
                conn.execute(
                    "UPDATE agents SET status = 'delisted' WHERE org_id = ?", (org_id,)
                )
                conn.execute(
                    "UPDATE manifests SET status = 'revoked' WHERE org_id = ?",
                    (org_id,),
                )
                for grant_row in conn.execute(
                    "SELECT grant_id, memo_id, buyer_org, seller_org FROM grants"
                    " WHERE (buyer_org = ? OR seller_org = ?)"
                    " AND status IN ('issued', 'active')",
                    (org_id, org_id),
                ).fetchall():
                    counterparty = (
                        grant_row["seller_org"]
                        if grant_row["buyer_org"] == org_id
                        else grant_row["buyer_org"]
                    )
                    self._add_revocation(
                        conn,
                        type="grant",
                        subject=grant_row["grant_id"],
                        reason_code=reason_code,
                        now=now,
                        grant_id=grant_row["grant_id"],
                        memo_id=grant_row["memo_id"],
                        target_org=counterparty,
                        created_by=None,
                    )
                    conn.execute(
                        "UPDATE grants SET status = 'revoked', revoked_at = ?"
                        " WHERE grant_id = ?",
                        (timeutil.rfc3339(now), grant_row["grant_id"]),
                    )
                self._bump_index(conn)
                self._audit(
                    conn,
                    "org.delisted",
                    now=now,
                    target_org=org_id,
                    decision="delist",
                    reason_code=reason_code,
                )
                return self._org_record(conn, org_id)

    # ------------------------------------------------------------------
    # memos
    # ------------------------------------------------------------------

    def _load_memo(
        self, conn: sqlite3.Connection, memo_id: str
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        row = conn.execute("SELECT * FROM memos WHERE memo_id = ?", (memo_id,)).fetchone()
        if row is None:
            raise NotFound(message="memo not found", details={"memo_id": memo_id})
        return row, from_json(row["memo"])

    def _party(self, memo: dict[str, Any], actor_org: str, *, action: str) -> None:
        buyer = memo["buyer"]["org_id"]
        seller = memo["seller"]["org_id"]
        if actor_org not in (buyer, seller):
            raise Forbidden(
                message=f"only the buyer or seller may {action} this memo",
                details={"memo_id": memo["memo_id"]},
            )

    def _save_memo(
        self, conn: sqlite3.Connection, memo: dict[str, Any], now: datetime
    ) -> None:
        conn.execute(
            "UPDATE memos SET state = ?, updated_at = ?, grant_id = ?, memo = ?,"
            " buyer_agent = ?, seller_agent = ?, expires_at = ?, expires_ts = ?"
            " WHERE memo_id = ?",
            (
                memo["state"],
                timeutil.rfc3339(now),
                memo.get("grant_id"),
                to_json(memo),
                memo["buyer"]["agent_id"],
                memo["seller"]["agent_id"],
                memo["expires_at"],
                timeutil.unix_seconds(timeutil.parse_rfc3339(memo["expires_at"])),
                memo["memo_id"],
            ),
        )

    def _memo_transition(
        self,
        conn: sqlite3.Connection,
        memo: dict[str, Any],
        *,
        to_state: str,
        actor_org: str,
        action: str,
        now: datetime,
        reason_code: str | None = None,
    ) -> None:
        from_state = memo["state"]
        memo["state"] = to_state
        self._save_memo(conn, memo, now)
        conn.execute(
            "INSERT INTO memo_events(memo_id, from_state, to_state, actor_org, action,"
            " reason_code, created_at, created_ts) VALUES(?,?,?,?,?,?,?,?)",
            (
                memo["memo_id"],
                from_state,
                to_state,
                actor_org,
                action,
                reason_code,
                timeutil.rfc3339(now),
                timeutil.unix_seconds(now),
            ),
        )

    def _expire_memo(
        self, conn: sqlite3.Connection, memo: dict[str, Any], *, actor: str | None, now: datetime
    ) -> None:
        self._memo_transition(
            conn,
            memo,
            to_state="expired",
            actor_org=actor,
            action="expire",
            now=now,
        )
        self._audit(
            conn,
            "memo.expired",
            now=now,
            actor_org=actor or memo["buyer"]["org_id"],
            target_org=memo["seller"]["org_id"],
            agent_id=memo["seller"]["agent_id"],
            memo_id=memo["memo_id"],
            decision="expire",
        )

    def _run_idempotent(
        self, scope: str, key: str | None, request: Any, fn: Callable[[], dict]
    ) -> dict:
        with self._lock:
            if key is None:
                return fn()
            if not isinstance(key, str) or not 1 <= len(key) <= 128:
                raise AfdnsError(
                    "invalid_request", "idempotency_key must be 1-128 characters"
                )
            try:
                request_hash = canonical.digest(request)
            except (ValueError, TypeError) as exc:
                raise AfdnsError(
                    "invalid_request", f"request cannot be canonicalized: {exc}"
                ) from None
            now = self._now()
            cutoff = timeutil.unix_seconds(now) - IDEMPOTENCY_TTL_SECONDS
            conn = self._store.conn
            row = conn.execute(
                "SELECT request_hash, response, created_ts FROM idempotency"
                " WHERE scope = ? AND key = ?",
                (scope, key),
            ).fetchone()
            if row is not None and row["created_ts"] >= cutoff:
                if not hmac.compare_digest(row["request_hash"], request_hash):
                    raise Conflict(
                        "idempotency_conflict",
                        "the same idempotency key was used for a different request",
                    )
                return from_json(row["response"])
            response = fn()
            # shortcut: the response is stored after the operation commits; a
            # crash in between can duplicate work on retry. Fine for the
            # reference registry, not for an operated root.
            with self._store.tx() as tx:
                tx.execute(
                    "INSERT OR REPLACE INTO idempotency(scope, key, request_hash, response,"
                    " created_at, created_ts) VALUES(?,?,?,?,?,?)",
                    (
                        scope,
                        key,
                        request_hash,
                        to_json(response),
                        timeutil.rfc3339(now),
                        timeutil.unix_seconds(now),
                    ),
                )
            return response

    def _sign_memo(
        self, conn: sqlite3.Connection, org_id: str, memo: dict[str, Any]
    ) -> dict:
        return self._sign(conn, org_id, memo_mod.signable_terms(memo), MEMO_TYP)

    def request_connection(
        self,
        buyer_org,
        *,
        seller_org_id,
        seller_agent_id,
        purpose,
        scopes,
        data_classes=(),
        requested_ttl_seconds=3600,
        max_calls=100,
        price_ack=None,
        approval="human",
        callback=None,
        user_ref=None,
        idempotency_key=None,
    ) -> dict:
        request = {
            "buyer_org": buyer_org,
            "seller_org_id": seller_org_id,
            "seller_agent_id": seller_agent_id,
            "purpose": purpose,
            "scopes": list(scopes) if isinstance(scopes, (list, tuple)) else scopes,
            "data_classes": list(data_classes)
            if isinstance(data_classes, (list, tuple))
            else data_classes,
            "requested_ttl_seconds": requested_ttl_seconds,
            "max_calls": max_calls,
            "price_ack": price_ack,
            "approval": approval,
            "callback": callback,
            "user_ref": user_ref,
        }

        def create() -> dict:
            with self._lock:
                now = self._now()
                with self._store.tx() as conn:
                    self._org_row(conn, buyer_org)
                    self._org_row(conn, seller_org_id)
                    agent = conn.execute(
                        "SELECT * FROM agents WHERE org_id = ? AND agent_id = ?",
                        (seller_org_id, seller_agent_id),
                    ).fetchone()
                    if agent is None:
                        raise NotFound(message="seller agent not found")
                    if agent["status"] != "active":
                        raise Gone("revoked", "seller agent is not active")
                    if revocation_mod.find(
                        conn, org_id=seller_org_id, agent_id=seller_agent_id, kid=agent["kid"]
                    ):
                        raise Gone("revoked", "seller agent is revoked")

                    if not isinstance(purpose, str) or not 1 <= len(purpose) <= 500:
                        raise AfdnsError("invalid_request", "purpose must be 1-500 characters")
                    if not isinstance(scopes, (list, tuple)) or not 1 <= len(scopes) <= 50:
                        raise AfdnsError("invalid_request", "scopes must hold 1-50 entries")
                    if any(not isinstance(scope, str) or not 1 <= len(scope) <= 120 for scope in scopes):
                        raise AfdnsError("invalid_request", "each scope must be 1-120 characters")
                    if not isinstance(data_classes, (list, tuple)) or len(data_classes) > 50:
                        raise AfdnsError("invalid_request", "data_classes must be a list")
                    if any(
                        not isinstance(item, str) or not 1 <= len(item) <= 80
                        for item in data_classes
                    ):
                        raise AfdnsError("invalid_request", "invalid data class")
                    if not isinstance(requested_ttl_seconds, int) or isinstance(
                        requested_ttl_seconds, bool
                    ) or not memo_mod.MIN_TTL_SECONDS <= requested_ttl_seconds <= memo_mod.MAX_TTL_SECONDS:
                        raise AfdnsError(
                            "invalid_request",
                            "requested_ttl_seconds must be 60-86400",
                        )
                    if not isinstance(max_calls, int) or isinstance(max_calls, bool) or not 1 <= max_calls <= 1000000:
                        raise AfdnsError("invalid_request", "max_calls must be 1-1000000")
                    if approval not in ("human", "policy", "auto"):
                        raise AfdnsError("invalid_request", "approval is invalid")
                    if callback is not None and (
                        not isinstance(callback, str)
                        or not callback.startswith("https://")
                        or len(callback) > 2000
                    ):
                        raise AfdnsError("invalid_request", "callback must be an https URL")
                    if user_ref is not None and (
                        not isinstance(user_ref, str) or not 1 <= len(user_ref) <= 120
                    ):
                        raise AfdnsError("invalid_request", "user_ref must be 1-120 characters")

                    if price_ack is None:
                        manifest_row = conn.execute(
                            "SELECT price_amount, price_mode FROM manifests WHERE digest = ?",
                            (agent["current_digest"],),
                        ).fetchone() if agent["current_digest"] else None
                        if manifest_row is not None and manifest_row["price_amount"] is not None:
                            amount = manifest_row["price_amount"]
                            if isinstance(amount, float) and amount.is_integer():
                                amount = int(amount)
                            price_ack_value = {
                                "unit": "UAP",
                                "amount": amount,
                                "mode": manifest_row["price_mode"],
                            }
                        else:
                            price_ack_value = {"unit": "UAP", "amount": 0, "mode": "per_call"}
                    else:
                        price_ack_value = dict(price_ack)
                    memo_mod.check_price_ack(price_ack_value)

                    buyer_agent = conn.execute(
                        "SELECT agent_id FROM agents WHERE org_id = ? AND status = 'active'"
                        " ORDER BY agent_id LIMIT 1",
                        (buyer_org,),
                    ).fetchone()
                    buyer_agent_id = (
                        buyer_agent["agent_id"] if buyer_agent else ids.new_id("agt")
                    )
                    created = timeutil.rfc3339(now)
                    expires = timeutil.rfc3339(
                        now + timedelta(seconds=memo_mod.MEMO_TTL_SECONDS)
                    )
                    buyer = {"org_id": buyer_org, "agent_id": buyer_agent_id}
                    if user_ref is not None:
                        buyer["user_ref"] = user_ref
                    memo: dict[str, Any] = {
                        "memo_id": ids.new_id("memo"),
                        "schema_version": memo_mod.MEMO_SCHEMA_VERSION,
                        "state": "sent",
                        "buyer": buyer,
                        "seller": {
                            "org_id": seller_org_id,
                            "agent_id": seller_agent_id,
                        },
                        "purpose": purpose,
                        "scopes": list(scopes),
                        "data_classes": list(data_classes),
                        "requested_ttl_seconds": requested_ttl_seconds,
                        "max_calls": max_calls,
                        "price_ack": price_ack_value,
                        "approval": approval,
                        "created_at": created,
                        "expires_at": expires,
                        "buyer_signature": None,
                    }
                    if callback is not None:
                        memo["callback"] = callback
                    memo["buyer_signature"] = self._sign_memo(conn, buyer_org, memo)
                    validation.validate_memo(memo)
                    conn.execute(
                        "INSERT INTO memos(memo_id, buyer_org, buyer_agent, seller_org,"
                        " seller_agent, state, created_at, created_ts, expires_at,"
                        " expires_ts, updated_at, memo)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            memo["memo_id"],
                            buyer_org,
                            buyer_agent_id,
                            seller_org_id,
                            seller_agent_id,
                            memo["state"],
                            created,
                            timeutil.unix_seconds(now),
                            expires,
                            timeutil.unix_seconds(now)
                            + memo_mod.MEMO_TTL_SECONDS,
                            created,
                            to_json(memo),
                        ),
                    )
                    conn.execute(
                        "INSERT INTO memo_events(memo_id, from_state, to_state, actor_org,"
                        " action, created_at, created_ts) VALUES(?,?,?,?,?,?,?)",
                        (
                            memo["memo_id"],
                            None,
                            "sent",
                            buyer_org,
                            "request",
                            created,
                            timeutil.unix_seconds(now),
                        ),
                    )
                    self._audit(
                        conn,
                        "memo.created",
                        now=now,
                        actor_org=buyer_org,
                        target_org=seller_org_id,
                        agent_id=seller_agent_id,
                        memo_id=memo["memo_id"],
                        user_ref=user_ref,
                        decision="request",
                    )
                    return memo

        return self._run_idempotent(
            "request_connection", idempotency_key, request, create
        )

    def get_memo(self, actor_org, memo_id) -> dict:
        with self._lock:
            conn = self._store.conn
            row, memo = self._load_memo(conn, memo_id)
            self._party(memo, actor_org, action="read")
            now = self._now()
            if memo["state"] in memo_mod.ACTIVE_STATES and row["expires_ts"] <= timeutil.unix_seconds(now):
                with self._store.tx() as tx:
                    row, memo = self._load_memo(tx, memo_id)
                    if memo["state"] in memo_mod.ACTIVE_STATES and row["expires_ts"] <= timeutil.unix_seconds(now):
                        self._expire_memo(tx, memo, actor=None, now=now)
            return memo

    def list_memos(
        self, actor_org, *, role=None, state=None, cursor=None, limit=20
    ) -> dict:
        limit = _check_limit(limit)
        role, state = _blank(role), _blank(state)
        if role is not None and role not in ("buyer", "seller"):
            raise AfdnsError("invalid_request", "role must be buyer or seller")
        if state is not None and state not in memo_mod.ALL_STATES:
            raise AfdnsError("invalid_request", "unknown memo state")
        with self._lock:
            conn = self._store.conn
            self._org_row(conn, actor_org, active=False)
            clauses = []
            params: list[Any] = []
            if role == "buyer":
                clauses.append("buyer_org = ?")
                params.append(actor_org)
            elif role == "seller":
                clauses.append("seller_org = ?")
                params.append(actor_org)
            else:
                clauses.append("(buyer_org = ? OR seller_org = ?)")
                params.extend([actor_org, actor_org])
            if state is not None:
                clauses.append("state = ?")
                params.append(state)
            offset = 0
            if cursor is not None:
                offset = decode_cursor(cursor, kind="memos")["o"]
            rows = conn.execute(
                "SELECT memo FROM memos WHERE "
                + " AND ".join(clauses)
                + " ORDER BY created_ts DESC, memo_id DESC LIMIT ? OFFSET ?",
                (*params, limit + 1, offset),
            ).fetchall()
            has_more = len(rows) > limit
            items = [from_json(row["memo"]) for row in rows[:limit]]
            return {
                "items": items,
                "next_cursor": encode_cursor({"t": "memos", "o": offset + len(items)})
                if has_more
                else None,
                "has_more": has_more,
            }

    def respond_to_memo(
        self,
        actor_org,
        memo_id,
        *,
        action,
        approved_ttl_seconds=None,
        counter=None,
        idempotency_key=None,
    ) -> dict:
        request = {
            "actor_org": actor_org,
            "memo_id": memo_id,
            "action": action,
            "approved_ttl_seconds": approved_ttl_seconds,
            "counter": counter,
        }

        def respond() -> dict:
            with self._lock:
                now = self._now()
                expired_state: dict[str, Any] | None = None
                with self._store.tx() as conn:
                    self._org_row(conn, actor_org)
                    row, memo = self._load_memo(conn, memo_id)
                    self._party(memo, actor_org, action="respond to")
                    buyer_org = memo["buyer"]["org_id"]
                    seller_org = memo["seller"]["org_id"]
                    if memo["state"] == "expired":
                        raise AfdnsError("memo_expired", "memo has expired")
                    if memo["state"] in memo_mod.ACTIVE_STATES and row["expires_ts"] <= timeutil.unix_seconds(now):
                        self._expire_memo(conn, memo, actor=None, now=now)
                        expired_state = memo
                    else:
                        if action not in ("accept", "deny", "counter"):
                            raise AfdnsError("invalid_request", "action must be accept, deny, or counter")

                        if actor_org == seller_org:
                            if action == "accept":
                                if memo["state"] not in ("sent", "viewed"):
                                    raise Conflict(
                                        "memo_state_invalid",
                                        "memo is not awaiting seller acceptance",
                                        details={"state": memo["state"]},
                                    )
                                if counter is not None:
                                    raise AfdnsError(
                                        "invalid_request", "counter is only valid with action=counter"
                                    )
                                approved = (
                                    memo["requested_ttl_seconds"]
                                    if approved_ttl_seconds is None
                                    else memo_mod.check_ttl(approved_ttl_seconds)
                                )
                                if approved > memo["requested_ttl_seconds"]:
                                    raise AfdnsError(
                                        "invalid_request",
                                        "approved_ttl_seconds exceeds the requested TTL",
                                    )
                                memo["approved_ttl_seconds"] = approved
                                memo["seller_signature"] = self._sign_memo(
                                    conn, seller_org, memo
                                )
                                self._memo_transition(
                                    conn,
                                    memo,
                                    to_state="accepted",
                                    actor_org=actor_org,
                                    action="accept",
                                    now=now,
                                )
                                conn.execute(
                                    "INSERT OR IGNORE INTO agent_peers(seller_org, buyer_org,"
                                    " created_at) VALUES(?,?,?)",
                                    (seller_org, buyer_org, timeutil.rfc3339(now)),
                                )
                                validation.validate_memo(memo)
                                self._audit(
                                    conn,
                                    "memo.accepted",
                                    now=now,
                                    actor_org=seller_org,
                                    target_org=buyer_org,
                                    agent_id=memo["seller"]["agent_id"],
                                    memo_id=memo_id,
                                    decision="accept",
                                )
                            elif action == "deny":
                                if memo["state"] not in ("sent", "viewed", "countered"):
                                    raise Conflict(
                                        "memo_state_invalid",
                                        "memo cannot be denied in this state",
                                        details={"state": memo["state"]},
                                    )
                                memo["seller_signature"] = self._sign_memo(
                                    conn, seller_org, memo
                                )
                                self._memo_transition(
                                    conn,
                                    memo,
                                    to_state="denied",
                                    actor_org=actor_org,
                                    action="deny",
                                    now=now,
                                )
                                validation.validate_memo(memo)
                                self._audit(
                                    conn,
                                    "memo.denied",
                                    now=now,
                                    actor_org=seller_org,
                                    target_org=buyer_org,
                                    agent_id=memo["seller"]["agent_id"],
                                    memo_id=memo_id,
                                    decision="deny",
                                )
                            else:
                                if memo["state"] not in ("sent", "viewed", "countered"):
                                    raise Conflict(
                                        "memo_state_invalid",
                                        "memo cannot be countered in this state",
                                        details={"state": memo["state"]},
                                    )
                                if approved_ttl_seconds is not None:
                                    raise AfdnsError(
                                        "invalid_request",
                                        "approved_ttl_seconds is invalid with action=counter",
                                    )
                                if counter is None:
                                    raise AfdnsError(
                                        "invalid_request", "counter is required for action=counter"
                                    )
                                memo_mod.check_counter(memo, counter)
                                memo["counter"] = dict(counter)
                                memo["seller_signature"] = self._sign_memo(
                                    conn, seller_org, memo
                                )
                                self._memo_transition(
                                    conn,
                                    memo,
                                    to_state="countered",
                                    actor_org=actor_org,
                                    action="counter",
                                    now=now,
                                )
                                validation.validate_memo(memo)
                                self._audit(
                                    conn,
                                    "memo.countered",
                                    now=now,
                                    actor_org=seller_org,
                                    target_org=buyer_org,
                                    agent_id=memo["seller"]["agent_id"],
                                    memo_id=memo_id,
                                    decision="counter",
                                )
                        elif actor_org == buyer_org:
                            if memo["state"] != "countered":
                                raise Conflict(
                                    "memo_state_invalid",
                                    "the buyer may only accept or deny a countered memo",
                                    details={"state": memo["state"]},
                                )
                            if approved_ttl_seconds is not None:
                                raise AfdnsError(
                                    "invalid_request",
                                    "approved_ttl_seconds is set by the seller",
                                )
                            if action == "counter":
                                raise Conflict(
                                    "memo_state_invalid",
                                    "the buyer cannot counter a counter",
                                    details={"state": memo["state"]},
                                )
                            if action == "accept":
                                if counter is not None:
                                    raise AfdnsError(
                                        "invalid_request", "counter is not valid with action=accept"
                                    )
                                memo_mod.apply_counter(memo, memo["counter"])
                                memo["buyer_signature"] = self._sign_memo(
                                    conn, buyer_org, memo
                                )
                                self._memo_transition(
                                    conn,
                                    memo,
                                    to_state="accepted",
                                    actor_org=actor_org,
                                    action="accept",
                                    now=now,
                                )
                                conn.execute(
                                    "INSERT OR IGNORE INTO agent_peers(seller_org, buyer_org,"
                                    " created_at) VALUES(?,?,?)",
                                    (seller_org, buyer_org, timeutil.rfc3339(now)),
                                )
                                validation.validate_memo(memo)
                                self._audit(
                                    conn,
                                    "memo.accepted",
                                    now=now,
                                    actor_org=buyer_org,
                                    target_org=seller_org,
                                    agent_id=memo["seller"]["agent_id"],
                                    memo_id=memo_id,
                                    decision="accept",
                                )
                            elif action == "deny":
                                if counter is not None:
                                    raise AfdnsError(
                                        "invalid_request", "counter is not valid with action=deny"
                                    )
                                self._memo_transition(
                                    conn,
                                    memo,
                                    to_state="denied",
                                    actor_org=actor_org,
                                    action="deny",
                                    now=now,
                                )
                                validation.validate_memo(memo)
                                self._audit(
                                    conn,
                                    "memo.denied",
                                    now=now,
                                    actor_org=buyer_org,
                                    target_org=seller_org,
                                    agent_id=memo["seller"]["agent_id"],
                                    memo_id=memo_id,
                                    decision="deny",
                                )
                if expired_state is not None:
                    raise AfdnsError("memo_expired", "memo has expired")
                return memo

        return self._run_idempotent(
            "respond_to_memo", idempotency_key, request, respond
        )

    def cancel_memo(self, actor_org, memo_id, *, reason_code=None) -> dict:
        if reason_code is not None and reason_code not in revocation_mod.REASON_CODES:
            raise AfdnsError("invalid_request", "unknown reason_code")
        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                self._org_row(conn, actor_org)
                row, memo = self._load_memo(conn, memo_id)
                self._party(memo, actor_org, action="cancel")
                if memo["state"] == "expired":
                    raise AfdnsError("memo_expired", "memo has expired")
                if memo["state"] not in memo_mod.ACTIVE_STATES:
                    raise Conflict(
                        "memo_state_invalid",
                        "memo cannot be cancelled after a grant is issued",
                        details={"state": memo["state"]},
                    )
                if row["expires_ts"] <= timeutil.unix_seconds(now):
                    self._expire_memo(conn, memo, actor=None, now=now)
                else:
                    self._memo_transition(
                        conn,
                        memo,
                        to_state="revoked",
                        actor_org=actor_org,
                        action="cancel",
                        now=now,
                        reason_code=reason_code,
                    )
                    self._audit(
                        conn,
                        "memo.cancelled",
                        now=now,
                        actor_org=actor_org,
                        target_org=memo["seller"]["org_id"]
                        if actor_org == memo["buyer"]["org_id"]
                        else memo["buyer"]["org_id"],
                        agent_id=memo["seller"]["agent_id"],
                        memo_id=memo_id,
                        decision="cancel",
                        reason_code=reason_code,
                    )
                    return memo
            raise AfdnsError("memo_expired", "memo has expired")

    def expire_memos(self) -> int:
        with self._lock:
            now = self._now()
            count = 0
            with self._store.tx() as conn:
                rows = conn.execute(
                    "SELECT * FROM memos WHERE state IN ('sent','viewed','countered','accepted')"
                    " AND expires_ts <= ?",
                    (timeutil.unix_seconds(now),),
                ).fetchall()
                for row in rows:
                    memo = from_json(row["memo"])
                    self._expire_memo(conn, memo, actor=None, now=now)
                    count += 1
                return count

    # ------------------------------------------------------------------
    # grants
    # ------------------------------------------------------------------

    def _grant_row(
        self, conn: sqlite3.Connection, grant_id: str
    ) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM grants WHERE grant_id = ?", (grant_id,)
        ).fetchone()
        if row is None:
            raise NotFound(message="grant not found", details={"grant_id": grant_id})
        return row

    def issue_grant(
        self,
        actor_org,
        *,
        memo_id,
        cnf,
        requested_ttl_seconds=None,
        idempotency_key=None,
    ) -> dict:
        request = {
            "actor_org": actor_org,
            "memo_id": memo_id,
            "cnf": cnf,
            "requested_ttl_seconds": requested_ttl_seconds,
        }

        def issue() -> dict:
            with self._lock:
                now = self._now()
                expired = False
                with self._store.tx() as conn:
                    self._org_row(conn, actor_org)
                    row, memo = self._load_memo(conn, memo_id)
                    if actor_org != memo["buyer"]["org_id"]:
                        raise Forbidden(message="only the buyer may issue a grant for this memo")
                    if (
                        memo["state"] in memo_mod.ACTIVE_STATES
                        and row["expires_ts"] <= timeutil.unix_seconds(now)
                    ):
                        self._expire_memo(conn, memo, actor=None, now=now)
                        expired = True
                    elif memo["state"] == "expired":
                        expired = True
                    elif memo["state"] != "accepted":
                        raise Conflict(
                            "memo_not_accepted",
                            "memo is not accepted; a grant cannot be issued",
                            details={"state": memo["state"]},
                        )
                    if not expired:
                        buyer_org = memo["buyer"]["org_id"]
                        seller_org = memo["seller"]["org_id"]
                        agent_id = memo["seller"]["agent_id"]
                        self._org_row(conn, buyer_org)
                        self._org_row(conn, seller_org)
                        agent = conn.execute(
                            "SELECT * FROM agents WHERE org_id = ? AND agent_id = ?",
                            (seller_org, agent_id),
                        ).fetchone()
                        if agent is None or agent["status"] != "active":
                            raise Gone("revoked", "seller agent is not active")
                        if revocation_mod.find(
                            conn, org_id=seller_org, agent_id=agent_id, kid=agent["kid"]
                        ):
                            raise Gone("revoked", "seller agent is revoked")
                        approved = memo.get("approved_ttl_seconds") or memo["requested_ttl_seconds"]
                        ttl = grant_mod.check_ttl(requested_ttl_seconds, approved)
                        cnf_value = grant_mod.validate_cnf(cnf)
                        grant_id = ids.new_id("grt")
                        claims = grant_mod.build_claims(
                            issuer=self.issuer,
                            memo=memo,
                            grant_id=grant_id,
                            cnf=cnf_value,
                            ttl_seconds=ttl,
                            now=now,
                        )
                        root = self._ensure_root_key(conn)
                        token = grant_mod.sign_claims(
                            claims, root["private_pem"], root["kid"]
                        )
                        issued_at = timeutil.rfc3339(now)
                        expires_at = timeutil.rfc3339(
                            timeutil.from_unix(claims["exp"])
                        )
                        conn.execute(
                            "INSERT INTO grants(grant_id, jti, memo_id, buyer_org,"
                            " seller_org, agent_id, status, iat, exp, issued_at,"
                            " expires_at, claims, cnf) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                grant_id,
                                claims["jti"],
                                memo_id,
                                buyer_org,
                                seller_org,
                                agent_id,
                                "issued",
                                claims["iat"],
                                claims["exp"],
                                issued_at,
                                expires_at,
                                to_json(claims),
                                to_json(cnf_value),
                            ),
                        )
                        memo["grant_id"] = grant_id
                        self._memo_transition(
                            conn,
                            memo,
                            to_state="grant_issued",
                            actor_org=actor_org,
                            action="grant",
                            now=now,
                        )
                        self._audit(
                            conn,
                            "grant.issued",
                            now=now,
                            actor_org=buyer_org,
                            target_org=seller_org,
                            agent_id=agent_id,
                            memo_id=memo_id,
                            grant_id=grant_id,
                            decision="issue",
                        )
                if expired:
                    raise AfdnsError("memo_expired", "memo has expired")
                return {
                    "grant_id": grant_id,
                    "grant": token,
                    "claims": claims,
                    "expires_at": expires_at,
                }

        return self._run_idempotent("issue_grant", idempotency_key, request, issue)

    def _grant_status(
        self,
        conn: sqlite3.Connection,
        *,
        claims: dict[str, Any],
        row: sqlite3.Row,
        now: datetime,
        root_kid: str,
    ) -> tuple[str, str | None]:
        revocation = revocation_mod.find(
            conn,
            grant_id=claims["grant_id"],
            org_id=claims["aud"],
            agent_id=claims["agent_id"],
            kid=root_kid,
        )
        if revocation is not None:
            reason = (
                "grant_revoked"
                if revocation["type"] == "grant"
                else "revoked"
            )
            return "revoked", reason
        buyer = conn.execute(
            "SELECT status FROM orgs WHERE org_id = ?", (claims["sub"],)
        ).fetchone()
        seller = conn.execute(
            "SELECT status FROM orgs WHERE org_id = ?", (claims["aud"],)
        ).fetchone()
        agent = conn.execute(
            "SELECT status FROM agents WHERE org_id = ? AND agent_id = ?",
            (claims["aud"], claims["agent_id"]),
        ).fetchone()
        if (
            buyer is None
            or buyer["status"] != "active"
            or seller is None
            or seller["status"] != "active"
            or agent is None
            or agent["status"] != "active"
        ):
            return "revoked", "revoked"
        if row["status"] in ("revoked",):
            return "revoked", "grant_revoked"
        if row["status"] in ("completed", "failed"):
            return "revoked", "grant_revoked"
        if timeutil.unix_seconds(now) > claims["exp"] + grant_mod.CLOCK_SKEW_SECONDS:
            return "expired", "grant_expired"
        return "active", None

    def verify_grant(
        self,
        grant,
        *,
        expected_audience=None,
        expected_agent_id=None,
        consume=False,
        dpop_proof=None,
        dpop_htm=None,
        dpop_htu=None,
        mtls_thumbprint=None,
        viewer_org=None,
    ) -> dict:
        if consume:
            with self._lock:
                return self._verify_grant(
                    self._store.conn,
                    self._now(),
                    grant,
                    expected_audience=expected_audience,
                    expected_agent_id=expected_agent_id,
                    consume=consume,
                    dpop_proof=dpop_proof,
                    dpop_htm=dpop_htm,
                    dpop_htu=dpop_htu,
                    mtls_thumbprint=mtls_thumbprint,
                    viewer_org=viewer_org,
                )
        with self._read_conn() as conn:
            return self._verify_grant(
                conn,
                self._now(),
                grant,
                expected_audience=expected_audience,
                expected_agent_id=expected_agent_id,
                consume=consume,
                dpop_proof=dpop_proof,
                dpop_htm=dpop_htm,
                dpop_htu=dpop_htu,
                mtls_thumbprint=mtls_thumbprint,
                viewer_org=viewer_org,
            )

    def _verify_grant(
        self,
        conn,
        now,
        grant,
        *,
        expected_audience=None,
        expected_agent_id=None,
        consume=False,
        dpop_proof=None,
        dpop_htm=None,
        dpop_htu=None,
        mtls_thumbprint=None,
        viewer_org=None,
    ) -> dict:
        header = grant_mod.header(grant)
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise AfdnsError("invalid_signature", "grant header lacks kid")
        root = conn.execute(
            "SELECT * FROM root_keys WHERE kid = ?", (kid,)
        ).fetchone()
        if root is None:
            raise AfdnsError("invalid_signature", "unknown grant signing key")
        if root["status"] != "active":
            raise AfdnsError("revoked", "grant signing key is revoked")
        claims = grant_mod.verify_token(grant, from_json(root["public_jwk"]))
        if claims["iss"] != self.issuer:
            raise AfdnsError("invalid_signature", "grant issuer is not this root")
        audience = expected_audience
        if viewer_org is not None:
            if expected_audience is not None and expected_audience != viewer_org:
                raise AfdnsError(
                    "grant_audience_mismatch",
                    "expected audience and viewer disagree",
                )
            audience = viewer_org
        if audience is not None and claims["aud"] != audience:
            raise AfdnsError(
                "grant_audience_mismatch",
                "grant is for another seller organization",
                details={"expected_audience": audience},
            )
        if expected_agent_id is not None and claims["agent_id"] != expected_agent_id:
            raise AfdnsError(
                "grant_audience_mismatch",
                "grant is for another agent",
                details={"expected_agent_id": expected_agent_id},
            )
        row = self._grant_row(conn, claims["grant_id"])
        if (
            row["jti"] != claims["jti"]
            or row["buyer_org"] != claims["sub"]
            or row["seller_org"] != claims["aud"]
            or row["agent_id"] != claims["agent_id"]
            or row["exp"] != claims["exp"]
        ):
            raise AfdnsError(
                "invalid_signature", "grant claims do not match the issued record"
            )
        status, reason = self._grant_status(
            conn, claims=claims, row=row, now=now, root_kid=kid
        )
        if status == "active":
            grant_mod.check_proof(
                claims["cnf"],
                dpop_proof=dpop_proof,
                dpop_htm=dpop_htm,
                dpop_htu=dpop_htu,
                mtls_thumbprint=mtls_thumbprint,
                now=now,
            )
            if consume:
                try:
                    with self._store.tx() as tx:
                        tx.execute(
                            "INSERT INTO grant_uses(jti, grant_id, used_at, used_ts,"
                            " thumbprint) VALUES(?,?,?,?,?)",
                            (
                                claims["jti"],
                                claims["grant_id"],
                                timeutil.rfc3339(now),
                                timeutil.unix_seconds(now),
                                claims["cnf"].get("jkt")
                                or claims["cnf"].get("x5t#S256"),
                            ),
                        )
                        tx.execute(
                            "UPDATE grants SET status = 'active' WHERE grant_id = ?"
                            " AND status = 'issued'",
                            (claims["grant_id"],),
                        )
                        tx.execute(
                            "UPDATE memos SET state = 'active'"
                            " WHERE memo_id = ? AND state = 'grant_issued'",
                            (claims["memo_id"],),
                        )
                        memo_row = tx.execute(
                            "SELECT * FROM memos WHERE memo_id = ?",
                            (claims["memo_id"],),
                        ).fetchone()
                        if memo_row is not None and memo_row["state"] == "active":
                            memo_obj = from_json(memo_row["memo"])
                            memo_obj["state"] = "active"
                            self._save_memo(tx, memo_obj, now)
                        self._audit(
                            tx,
                            "grant.used",
                            now=now,
                            actor_org=claims["sub"],
                            target_org=claims["aud"],
                            agent_id=claims["agent_id"],
                            memo_id=claims["memo_id"],
                            grant_id=claims["grant_id"],
                            decision="use",
                        )
                except sqlite3.IntegrityError:
                    raise AfdnsError(
                        "grant_replayed",
                        "grant jti has already been used",
                        details={"grant_id": claims["grant_id"]},
                    ) from None
        result: dict[str, Any] = {
            "status": status,
            "claims": claims,
            "revocation_version": revocation_mod.current_version(conn),
        }
        if reason is not None:
            result["reason"] = reason
        return result
    def introspect_grant(self, actor_org, grant) -> dict:
        with self._read_conn() as conn:
            now = self._now()
            header = grant_mod.header(grant)
            kid = header.get("kid")
            if not isinstance(kid, str):
                raise AfdnsError("invalid_signature", "grant header lacks kid")
            root = conn.execute(
                "SELECT * FROM root_keys WHERE kid = ?", (kid,)
            ).fetchone()
            if root is None:
                raise AfdnsError("invalid_signature", "unknown grant signing key")
            if root["status"] != "active":
                raise AfdnsError("revoked", "grant signing key is revoked")
            claims = grant_mod.verify_token(grant, from_json(root["public_jwk"]))
            if claims["iss"] != self.issuer:
                raise AfdnsError("invalid_signature", "grant issuer is not this root")
            if actor_org not in (None, "root", claims["aud"]):
                raise Forbidden(message="only the seller or the root may introspect a grant")
            row = self._grant_row(conn, claims["grant_id"])
            if (
                row["jti"] != claims["jti"]
                or row["buyer_org"] != claims["sub"]
                or row["seller_org"] != claims["aud"]
                or row["agent_id"] != claims["agent_id"]
                or row["exp"] != claims["exp"]
            ):
                raise AfdnsError(
                    "invalid_signature", "grant claims do not match the issued record"
                )
            status, reason = self._grant_status(
                conn, claims=claims, row=row, now=now, root_kid=kid
            )
            result: dict[str, Any] = {
                "status": status,
                "claims": claims,
                "revocation_version": revocation_mod.current_version(conn),
            }
            if reason is not None:
                result["reason"] = reason
            return result

    def revoke_grant(self, actor_org, grant_id, *, reason_code="buyer_revoked") -> dict:
        if reason_code not in revocation_mod.REASON_CODES:
            raise AfdnsError("invalid_request", "unknown reason_code")
        with self._lock:
            now = self._now()
            with self._store.tx() as conn:
                row = self._grant_row(conn, grant_id)
                is_root = actor_org in (None, "root")
                if not is_root and actor_org not in (row["buyer_org"], row["seller_org"]):
                    raise Forbidden(message="only the buyer or seller may revoke this grant")
                if row["status"] == "revoked":
                    existing = conn.execute(
                        "SELECT revocation_id FROM revocations"
                        " WHERE type = 'grant' AND subject = ? LIMIT 1",
                        (grant_id,),
                    ).fetchone()
                    return {
                        "grant_id": grant_id,
                        "status": "already_revoked",
                        "revocation_id": existing["revocation_id"] if existing else None,
                    }
                entry = self._add_revocation(
                    conn,
                    type="grant",
                    subject=grant_id,
                    reason_code=reason_code,
                    now=now,
                    grant_id=grant_id,
                    memo_id=row["memo_id"],
                    created_by=None if is_root else actor_org,
                    target_org=(
                        row["buyer_org"]
                        if actor_org == row["seller_org"]
                        else row["seller_org"]
                    ),
                    agent_id=row["agent_id"],
                )
                conn.execute(
                    "UPDATE grants SET status = 'revoked', revoked_at = ?"
                    " WHERE grant_id = ?",
                    (timeutil.rfc3339(now), grant_id),
                )
                return {
                    "grant_id": grant_id,
                    "status": "revoked",
                    "revocation_id": entry["revocation_id"],
                }

    # ------------------------------------------------------------------
    # connection reports
    # ------------------------------------------------------------------

    def report_connection(
        self,
        actor_org,
        *,
        memo_id,
        grant_id,
        outcome,
        receipt_digest=None,
        error_code=None,
        idempotency_key=None,
    ) -> dict:
        request = {
            "actor_org": actor_org,
            "memo_id": memo_id,
            "grant_id": grant_id,
            "outcome": outcome,
            "receipt_digest": receipt_digest,
            "error_code": error_code,
        }

        def report() -> dict:
            if outcome not in ("completed", "failed", "cancelled"):
                raise AfdnsError(
                    "invalid_request", "outcome must be completed, failed, or cancelled"
                )
            if receipt_digest is not None and (
                not isinstance(receipt_digest, str)
                or len(receipt_digest) != 71
                or not receipt_digest.startswith("sha256:")
                or any(char not in "0123456789abcdef" for char in receipt_digest[7:])
            ):
                raise AfdnsError(
                    "invalid_request", "receipt_digest must be a sha256 digest"
                )
            if error_code is not None and (
                not isinstance(error_code, str) or len(error_code) > 80
            ):
                raise AfdnsError("invalid_request", "error_code must be at most 80 characters")
            with self._lock:
                now = self._now()
                with self._store.tx() as conn:
                    self._org_row(conn, actor_org)
                    _, memo = self._load_memo(conn, memo_id)
                    self._party(memo, actor_org, action="report on")
                    grant = self._grant_row(conn, grant_id)
                    if grant["memo_id"] != memo_id:
                        raise NotFound(message="grant does not belong to this memo")
                    if memo["state"] not in ("grant_issued", "active"):
                        raise Conflict(
                            "memo_state_invalid",
                            "connection outcome is already recorded or the memo is not live",
                            details={"state": memo["state"]},
                        )
                    to_state = {
                        "completed": "completed",
                        "failed": "failed",
                        "cancelled": "revoked",
                    }[outcome]
                    self._memo_transition(
                        conn,
                        memo,
                        to_state=to_state,
                        actor_org=actor_org,
                        action=outcome,
                        now=now,
                        reason_code=error_code,
                    )
                    grant_status = {
                        "completed": "completed",
                        "failed": "failed",
                        "cancelled": "revoked",
                    }[outcome]
                    conn.execute(
                        "UPDATE grants SET status = ?, revoked_at = CASE"
                        " WHEN ? = 'revoked' THEN ? ELSE revoked_at END"
                        " WHERE grant_id = ?",
                        (
                            grant_status,
                            grant_status,
                            timeutil.rfc3339(now),
                            grant_id,
                        ),
                    )
                    event = self._audit(
                        conn,
                        "connection.reported",
                        now=now,
                        actor_org=actor_org,
                        target_org=memo["seller"]["org_id"]
                        if actor_org == memo["buyer"]["org_id"]
                        else memo["buyer"]["org_id"],
                        agent_id=memo["seller"]["agent_id"],
                        memo_id=memo_id,
                        grant_id=grant_id,
                        decision=outcome,
                        reason_code=error_code,
                        receipt_digest=receipt_digest,
                    )
                    return {
                        "event_id": event["event_id"],
                        "recorded_at": event["timestamp"],
                    }

        return self._run_idempotent(
            "report_connection", idempotency_key, request, report
        )

    # ------------------------------------------------------------------
    # audit
    # ------------------------------------------------------------------

    def audit_events(
        self,
        actor_org,
        *,
        event_type=None,
        org_id=None,
        agent_id=None,
        memo_id=None,
        grant_id=None,
        since=None,
        until=None,
        cursor=None,
        limit=50,
    ) -> dict:
        with self._lock:
            conn = self._store.conn
            event_type = _blank(event_type)
            org_id = _blank(org_id)
            agent_id = _blank(agent_id)
            memo_id = _blank(memo_id)
            grant_id = _blank(grant_id)
            scope: str | None = None
            if actor_org not in (None, "root"):
                row = conn.execute(
                    "SELECT org_id FROM orgs WHERE org_id = ?", (actor_org,)
                ).fetchone()
                if row is None:
                    raise Forbidden(message="unknown auditor organization")
                scope = actor_org
            return audit_mod.query_events(
                conn,
                actor_scope=scope,
                event_type=event_type,
                org_id=org_id,
                agent_id=agent_id,
                memo_id=memo_id,
                grant_id=grant_id,
                since=since,
                until=until,
                cursor=cursor,
                limit=limit,
            )

    # ------------------------------------------------------------------

    def close(self) -> None:
        self._store.close()


__all__ = [
    "Registry",
    "MANIFEST_TYP",
    "MEMO_TYP",
    "SUPPORTED_PROTOCOLS",
    "PAGE_TTL_MS",
    "POINTER_TTL_MS",
]
