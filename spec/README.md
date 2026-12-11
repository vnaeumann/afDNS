# afDNS Specification — 0.1.0-draft

| Field | Value |
|---|---|
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Draft; reference implementation in `../impl/` |
| License | Apache-2.0 |
| Normative terms | MUST, MUST NOT, SHOULD, SHOULD NOT, MAY per RFC 2119/8174 |

## 1. Scope

This specification defines the afDNS control-plane protocol:

- organization and agent identifiers;
- signed manifests and manifest discovery;
- connection memos and consent;
- entitlements and session grants;
- revocation, delisting, and audit events;
- the MCP and HTTP bindings;
- error behavior and security requirements.

It does not define the runtime protocol between buyer and seller. A2A, MCP,
ARD, and HTTP remain separate data-plane protocols.

The spec is a contract, not an implementation and not the operated service. The
process for writing, reviewing, and freezing it is in
[`../docs/development.md`](../docs/development.md).

## 2. Conformance

An implementation conforms to this specification if it implements:

1. the manifest schema and signature verification;
2. discovery and resolution;
3. the memo state machine;
4. session grant issuance and verification;
5. revocation consumption;
6. the error model;
7. the security requirements in `security.md`.

An implementation may omit the MCP binding if it implements the HTTP binding,
and vice versa. A conforming root registry MUST implement both.

## 3. Document map

| Document | Contents |
|---|---|
| [`protocol.md`](protocol.md) | Common types, identifiers, signatures, pagination, caching, state machines, bindings |
| [`manifest.md`](manifest.md) | Manifest fields, canonicalization, digest, signature, lifecycle |
| [`discovery.md`](discovery.md) | Search and resolve, MCP tools, HTTP endpoints, cache rules |
| [`mcp.md`](mcp.md) | MCP binding and the full tool catalog |
| [`memo.md`](memo.md) | Connection memo, states, counter-offer, auto-approval, signatures |
| [`grant.md`](grant.md) | Entitlement and session grant, claims, verification, TTL |
| [`revocation.md`](revocation.md) | Revocation list, key/agent/org revocation, delisting |
| [`errors.md`](errors.md) | Error codes and problem details |
| [`security.md`](security.md) | Normative security requirements |
| [`openapi.yaml`](openapi.yaml) | OpenAPI 3.1 HTTP binding |
| [`schemas/`](schemas/) | JSON Schema 2020-12 for manifest, memo, and grant |

## 4. Versioning

- The protocol version is `0.1.0-draft` until the first implementation-backed
  release.
- Requests carry `afdns_version`; the root responds with the version it used.
- Additive fields are minor versions; readers MUST ignore unknown fields.
- Breaking changes require a major version.
- The manifest, memo, and grant each carry a `schema_version`.
- Implementations publish a compatibility matrix. A root MUST reject an
  unsupported major version with `unsupported_version`.

## 5. Bindings

### MCP

- Endpoint: `https://{root}/mcp`.
- Transport: Streamable HTTP, stateless. No `initialize` handshake and no
  `Mcp-Session-Id`.
- Every request carries `_meta` with protocol version and client capabilities.
- Headers: `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` where applicable.
- Tool results are JSON objects; grants are never cacheable.

### HTTP

- Base path: `https://{root}/v1`.
- Content type: `application/json`; errors use `application/problem+json`.
- Auth: OAuth 2.1 bearer token or mTLS, depending on deployment.
- All endpoints are idempotent by design except memo transitions, which require
  an idempotency key.

## 6. Object overview

| Object | Prefix | Immutable | Signed by |
|---|---|---|---|
| Organization | `org_` | Identity is stable; keys rotate | Root |
| Agent | `agt_` | Identity is stable; manifest changes | Organization |
| Manifest | `sha256:` | Yes, by digest | Organization |
| Memo | `memo_` | Terms immutable after acceptance | Buyer and seller |
| Entitlement | `ent_` | Policy object; can be superseded | Root |
| Grant | `grt_` | Immutable token | Root |
| Revocation | `rev_` | Append-only | Root |
| Event | `evt_` | Append-only | Root |

## 7. Required flows

1. **Publish:** organization signs a manifest; root verifies and indexes the
   digest.
2. **Discover:** buyer searches; root returns normalized results with digests.
3. **Resolve:** buyer resolves an agent; root returns the signed manifest and
   endpoint metadata.
4. **Request:** buyer creates a memo; root routes it to the seller.
5. **Consent:** seller accepts, denies, or counters; buyer accepts a counter.
6. **Grant:** root issues a session grant bound to the accepted terms.
7. **Connect:** buyer connects directly to the seller; seller verifies the
   grant.
8. **Report:** either party reports completion or failure; audit is updated.
9. **Revoke:** either party or the root revokes; revocation propagates.

## 8. Status

This is a specification draft with a runnable reference implementation in
[`../impl/`](../impl/). The schemas are normative for the draft but may change
before 1.0. The implementation is not certified; its tests and known limits are
in `../impl/README.md` and `../impl/experiments/RESULTS.md`.
