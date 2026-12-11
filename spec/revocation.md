# Revocation and Delisting

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Related | `grant.md`, `manifest.md`, `errors.md` |

## 1. Purpose

Revocation invalidates a grant, key, agent, or organization delegation.
Delisting removes an organization from the root. Both are append-only facts;
neither deletes audit history.

## 2. Revocation list

```json
{
  "schema_version": "0.1.0",
  "version": 1842,
  "issued_at": "2026-11-20T10:10:00Z",
  "expires_at": "2026-11-20T10:10:30Z",
  "entries": [
    {
      "revocation_id": "rev_01J...",
      "type": "grant",
      "subject": "grt_01J...",
      "effective_at": "2026-11-20T10:09:55Z",
      "reason_code": "buyer_revoked",
      "grant_id": "grt_01J...",
      "memo_id": "memo_01J..."
    },
    {
      "revocation_id": "rev_01J...",
      "type": "key",
      "subject": "org_bankb_key_1",
      "effective_at": "2026-11-20T10:09:50Z",
      "reason_code": "key_compromise"
    }
  ],
  "signature": {
    "alg": "EdDSA",
    "kid": "afdns_revocation_key_2026_11",
    "jws": "eyJhbGciOiJFZERTQSIsImtpZCI6..."
  }
}
```

### Types

| Type | Subject | Effect |
|---|---|---|
| `grant` | `grant_id` | Grant cannot be used after the seller refreshes |
| `key` | `kid` | Manifests and grants signed by that key are untrusted |
| `agent` | `(org_id, agent_id)` | Agent is removed from discovery; grants are revoked |
| `org` | `org_id` | Delegation removed; all agents and grants revoked |

### Reason codes

`buyer_revoked`, `seller_revoked`, `root_policy`, `key_compromise`,
`agent_withdrawn`, `org_delisted`, `court_order`, `security_incident`.

Reason codes are categories, not free text. The detailed reason stays in the
protected decision record.

## 3. TTL and propagation

| Item | TTL | Notes |
|---|---|---|
| Revocation list | 30 seconds | `Cache-Control: public, max-age=30, must-revalidate` |
| Emergency denylist | 10 seconds | Optional; for active key compromise |
| JWKS | 5 minutes | Key rotation overlap |
| Manifest pointer | 60 seconds | Revalidate before a new connection |

The seller's refresh interval is the worst-case revocation window. A seller
that needs a shorter window uses introspection or a push notification.

The root SHOULD push a notification to subscribed sellers when a high-severity
revocation occurs. Push is an optimization; polling the signed list is the
baseline.

## 4. Endpoints

### HTTP

```http
GET /v1/revocations?since=1841
Authorization: Bearer ...
```

Returns the current list or a delta. A `since` older than the retained history
returns the full list with `full=true`.

```http
GET /.well-known/afdns/jwks.json
```

Returns the root's public keys for manifest, grant, and revocation
verification. Cache for five minutes; revalidate on `kid` miss.

### MCP

`verify_grant` returns the grant status and the revocation list version. A
seller-side client can fetch the list through the SDK; the MCP tool does not
expose the full list to buyers.

## 5. Delisting

Delisting is an organization-level revocation:

1. remove the organization's delegation and index entries;
2. revoke all of its agents;
3. revoke outstanding grants where the organization is buyer or seller;
4. mark its keys untrusted;
5. preserve audit records and the delisting decision;
6. publish the reason category, not the confidential evidence.

The organization's agents continue to run on its own infrastructure, but are
unreachable through afDNS.

## 6. Key rotation

- Publish the new key in the organization registry before signing with it.
- Keep the old key valid for a documented overlap (default 24 hours).
- New manifests and grants use the new key.
- Revoke the old key after the overlap.
- A compromised key is revoked immediately; the overlap does not apply.

## 7. Client behavior

A conforming client MUST:

- verify the revocation list signature and version;
- reject an older list than the last seen version;
- treat an expired list as stale, not as “no revocations”;
- fail closed for high-risk operations when the list cannot be refreshed;
- never cache a grant.

A seller MAY choose a stricter mode for high-value agents: introspection on
every request, or a local denylist refreshed every few seconds.

## 8. Audit

Every revocation and delisting emits an event:

```json
{
  "event_id": "evt_01J...",
  "type": "revocation.published",
  "timestamp": "2026-11-20T10:09:55Z",
  "actor_org": "org_01JBANKA",
  "target_org": "org_01JBANKB",
  "agent_id": "agt_01JDISPUTE",
  "memo_id": "memo_01J...",
  "grant_id": "grt_01J...",
  "decision": "revoke",
  "reason_code": "buyer_revoked"
}
```

Audit records are never deleted by revocation.

## 9. Errors

| Condition | Code |
|---|---|
| Revocation list stale | `revocation_stale` |
| Unknown grant | `not_found` |
| Not authorized to revoke | `forbidden` |
| Grant already revoked | `already_revoked` (idempotent success) |
| Org already delisted | `already_delisted` (idempotent success) |
