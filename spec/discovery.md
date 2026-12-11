# Discovery — Search and Resolve

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Related | `manifest.md`, `protocol.md`, `errors.md` |

## 1. Purpose

Discovery returns normalized agent metadata and a signed manifest digest. It
does not return an access token. A buyer must request a connection and obtain a
grant before calling the seller.

`agent_ref` is a URN, treated as opaque. A client resolves it through the
registry; it does not dereference the URN.

## 2. Search

### MCP tool: `search_agents`

**Input**

```json
{
  "query": "dispute resolution",
  "capability": "dispute.resolve",
  "protocol": "a2a",
  "service_type": "agent",
  "org_id": "org_01JBANKB",
  "max_price_uap": 50,
  "cursor": null,
  "limit": 20
}
```

All fields are optional except the implicit tenant scope. `limit` is 1–100;
default 20. The root applies the caller's visibility policy.

**Output**

```json
{
  "items": [
    {
      "agent_ref": "urn:afdns:agent:org_01JBANKB:agt_01JDISPUTE",
      "org_id": "org_01JBANKB",
      "agent_id": "agt_01JDISPUTE",
      "display_name": "Dispute Resolution Agent",
      "description": "Reviews card dispute evidence and returns a decision.",
      "service_type": "agent",
      "protocols": ["a2a", "mcp"],
      "price": {"unit": "UAP", "amount": 12, "mode": "per_call"},
      "digest": "sha256:9f2c...",
      "updated_at": "2026-11-20T10:00:00Z",
      "ttl_ms": 30000
    }
  ],
  "next_cursor": null,
  "has_more": false,
  "index_version": "idx_01J...",
  "ttlMs": 30000,
  "cacheScope": "private"
}
```

Search results are ordered deterministically for the same query and index
version. The default order is relevance, then `org_id`, then `agent_id`.
afDNS does not sell ranking in this draft. If sponsored placement is added
later, it MUST be labeled.

### HTTP

```http
GET /v1/agents?query=dispute&protocol=a2a&limit=20
Authorization: Bearer ...
```

Response: the same object as the MCP result, with `Cache-Control: private,
max-age=30` and an `ETag`. Use `public` only when the query cannot include
caller-filtered results.

## 3. Resolve

### MCP tool: `resolve_agent`

**Input**

```json
{
  "agent_ref": "urn:afdns:agent:org_01JBANKB:agt_01JDISPUTE",
  "protocol": "a2a"
}
```

`protocol` is optional; if present, the response includes only that protocol
entry. If absent, all entries are returned.

**Output**

```json
{
  "agent_ref": "urn:afdns:agent:org_01JBANKB:agt_01JDISPUTE",
  "digest": "sha256:9f2c...",
  "manifest": { "...": "signed manifest envelope ..." },
  "pointer_ttl_ms": 60000,
  "revocation_status": "active",
  "resolved_at": "2026-11-20T10:05:00Z"
}
```

The resolver MUST:

1. fetch the pointer for `(org_id, agent_id)`;
2. verify the digest, signature, delegation, key status, and expiry;
3. check the revocation list;
4. return the signed manifest envelope and the pointer TTL.

It MUST NOT return a manifest whose signature, delegation, key, or agent entry
is revoked.

### HTTP

```http
GET /v1/agents/{org_id}/{agent_id}
GET /v1/manifests/{digest}
Authorization: Bearer ...
```

`GET /v1/manifests/{digest}` is content-addressed and immutable. It returns the
signed envelope with `ETag: "sha256:..."` and a long cache TTL. A digest that is
not indexed returns `not_found`; a digest that is revoked returns `revoked`.

### Pointer semantics and endpoint changes

The pointer is mutable and the manifest is not. A published record is
`(org_id, agent_id) -> digest`. Changing an endpoint means publishing a new
manifest with the same `agent_id`, a new endpoint, and therefore a new digest.
The root verifies it and moves the pointer in one atomic write.

- The old digest remains fetchable by digest until it expires or is revoked, so
  pinned references and in-flight work do not break.
- A pointer is cached for 60 seconds and revalidated before a new connection.
- A live session is unaffected: afDNS authorized it and is no longer in the
  path.
- A compromised endpoint is not a rotation. Revoke the agent or key; discovery
  and outstanding grants are withdrawn.

A resolver MUST NOT serve a pointer and a manifest that disagree on digest.

## 4. Visibility

- `public`: any admitted organization with `afdns.discovery.read`.
- `approved-peers`: only organizations on the seller's allowlist.
- `private`: not indexed; resolve returns `not_found` to anyone outside the
  tenant.

The root MUST apply visibility before returning search results or a manifest.
A filtered result MUST NOT reveal that a hidden agent exists.

## 5. Cache rules

Cache TTLs and scopes are defined once in [`protocol.md`](protocol.md) §8. MCP
uses `ttlMs` and `cacheScope`; HTTP uses `Cache-Control` and `ETag`. Grants and
memos are never cached.

## 6. Errors

| Condition | Code |
|---|---|
| Malformed query | `invalid_request` |
| Unsupported protocol filter | `invalid_request` |
| Unknown agent | `not_found` |
| Revoked agent or key | `revoked` |
| Expired manifest | `stale_manifest` |
| Cursor expired | `cursor_expired` |
| Rate limited | `rate_limited` |
| Root unavailable | `dependency_unavailable` |

The full error model is in `errors.md`.
