# Protocol — Common Rules

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Related | `manifest.md`, `discovery.md`, `memo.md`, `grant.md`, `revocation.md`, `errors.md` |

## 1. Roles

| Role | Authenticates as | Can |
|---|---|---|
| Organization administrator | Organization | Publish, rotate keys, approve memos, delist agents |
| Buyer | Organization or agent | Search, resolve, request, present a grant |
| Seller | Organization or agent | Accept/deny/counter a memo, verify a grant, report |
| Auditor | Organization with audit scope | Query events, export records |
| Root operator | Root | Admit, delegate, revoke, delist, operate keys |

An agent acts on behalf of an organization. The grant names both the
organization and the agent; the seller must authorize both.

## 2. Identifiers

- `org_id`: `org_` followed by a ULID. Opaque.
- `agent_id`: `agt_` followed by a ULID. Opaque, unique within an organization.
- `memo_id`: `memo_` + ULID.
- `entitlement_id`: `ent_` + ULID.
- `grant_id`: `grt_` + ULID.
- `revocation_id`: `rev_` + ULID.
- `event_id`: `evt_` + ULID.
- `digest`: `sha256:` + lowercase hex of the SHA-256 over canonical bytes.

Identifiers are opaque. Clients MUST NOT parse them for meaning, ordering, or
tenancy. A display name and an optional `dns_name` are separate fields.

## 3. Time

- Timestamps are RFC 3339 in UTC, with a `Z` suffix.
- Durations are integer seconds, field names end in `_seconds`.
- TTL values are positive integers.
- Servers SHOULD allow a clock skew of at most 60 seconds when validating
  `iat` and `exp`; a grant that is expired by more than the skew MUST be
  rejected.

## 4. Canonical JSON and signatures

- Canonicalization: RFC 8785 JSON Canonicalization Scheme (JCS).
- Signature: JWS compact serialization over the canonical object with the
  `signature` field removed.
- Algorithms: `EdDSA` (Ed25519) RECOMMENDED; `ES256` allowed.
- The JWS header includes `alg`, `kid`, and `typ`.
- The manifest, memo acceptance, and grant are signed. A signature covers the
  exact canonical bytes; any change invalidates it.
- A verifier MUST resolve `kid` through the organization's or root's published
  JWKS and MUST reject an unknown or revoked key.

Example manifest signature envelope:

```json
{
  "manifest": { "...": "..." },
  "signature": {
    "alg": "EdDSA",
    "kid": "org_bankb_key_1",
    "jws": "eyJhbGciOiJFZERTQSIsImtpZCI6..."
  }
}
```

The digest is computed over the `manifest` object, not the envelope.

## 5. Authorization

- Every control-plane request carries an OAuth 2.1 access token or a mutually
  authenticated TLS identity.
- Scopes:
  - `afdns.discovery.read`
  - `afdns.memo.read`
  - `afdns.memo.write`
  - `afdns.grant.request`
  - `afdns.grant.revoke`
  - `afdns.audit.read`
  - `afdns.admin`
- The root MUST check that the token's audience is the root and that the scope
  covers the operation.
- The root MUST NOT accept a token issued for another service, and MUST NOT
  pass a client token to another service.

## 6. Idempotency

- Mutating HTTP requests SHOULD carry `Idempotency-Key`.
- MCP tools that mutate state accept `idempotency_key`.
- The root stores the key and the response for 24 hours.
- A repeated key with the same request returns the original response.
- A repeated key with a different request returns `idempotency_conflict`.

## 7. Pagination

- `limit`: integer 1–100, default 20.
- `cursor`: opaque string from the previous response.
- Response: `items`, `next_cursor` (nullable), `has_more` (boolean).
- Cursors MUST be stable for a snapshot; a changed index may invalidate a
  cursor, which returns `cursor_expired`.
- Clients MUST NOT construct cursors.

## 8. Caching

| Object | Cacheable | Default TTL | Notes |
|---|---|---|---|
| Manifest by digest | Yes | 3600 s | Immutable; `ETag` = digest |
| Agent pointer | Yes | 60 s | Mutable; revalidate before connect |
| Search result | Yes | 30 s | `cache_scope: private` when visibility-filtered; `public` only for an anonymous public-only query |
| Revocation list | Yes | 30 s | `must-revalidate`; signed |
| Memo | No | — | State changes |
| Grant | No | — | `no-store` |

MCP responses use `ttlMs` and `cacheScope`; HTTP responses use `Cache-Control`,
`ETag`, and `If-None-Match`.

`ttlMs` and `cacheScope` are MCP transport cache hints and stay camelCase. afDNS
object fields are snake_case: `ttl_ms` inside a search item and
`pointer_ttl_ms` on a resolve result are domain freshness values, not transport
headers.

## 9. Request metadata (MCP)

Every MCP request includes:

```json
"_meta": {
  "io.modelcontextprotocol/protocolVersion": "2026-07-28",
  "io.modelcontextprotocol/clientInfo": {"name": "buyer-host", "version": "1.0.0"},
  "io.modelcontextprotocol/clientCapabilities": {}
}
```

The root MUST reject a request missing the protocol version or capabilities
with `invalid_params`. The root SHOULD include `serverInfo` in every result.

## 10. State machines

### Memo

The memo states and allowed transitions are defined in [`memo.md`](memo.md)
§3. The root enforces them; any other transition returns `memo_state_invalid`.

### Grant

```
issued ──use──► active ──complete──► completed
   │                │
   ├──expire────────┴──► expired
   └──revoke───────────► revoked
```

A grant is a token, not a server-side session. The seller records first use for
replay detection; the root records issuance and revocation.

## 11. Audit events

Every state change emits an event:

```json
{
  "event_id": "evt_01J...",
  "type": "memo.accepted",
  "timestamp": "2026-11-20T10:15:00Z",
  "actor_org": "org_bank_b",
  "target_org": "org_bank_a",
  "agent_id": "agt_01J...",
  "memo_id": "memo_01J...",
  "grant_id": null,
  "user_ref": "usr_ref_7",
  "decision": "accept",
  "policy_version": 42,
  "reason_code": null
}
```

Events never contain payloads, attachments, or free-text business content
beyond a bounded `purpose` field on the memo.

## 12. Error model

- MCP: JSON-RPC error for protocol failures; tool result with `isError: true`
  for domain failures that the agent can correct.
- HTTP: RFC 9457 `application/problem+json`.
- Every error includes `code`, `message`, `request_id`, and `retryable`.
- Error codes are defined in `errors.md`.

## 13. Security requirements

The normative requirements are in `security.md`. The protocol assumes:

- TLS for all control-plane and data-plane connections;
- signed manifests and grants;
- audience-bound grants with proof-of-possession;
- no token passthrough;
- input validation and bounded sizes;
- revocation before trust;
- no payloads in the root.
