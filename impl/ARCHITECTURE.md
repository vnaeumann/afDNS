# Reference implementation — architecture

Status: implementation draft, version 0.1.0. The normative contract remains
`../spec/`. This document maps the contract to the code in `impl/`.

## Module map

| Module | Responsibility | Spec source |
|---|---|---|
| `afdns.canonical` | RFC 8785-style canonical bytes and SHA-256 digest | `spec/protocol.md` §4 |
| `afdns.crypto` | Ed25519 keys, JWS, JWKS, DPoP proof verification | `spec/protocol.md` §4, `spec/grant.md` §4 |
| `afdns.ids` | Crockford ULIDs and prefixed identifiers | `spec/protocol.md` §2 |
| `afdns.validation` | JSON Schema 2020-12 validation for manifest, memo, grant | `spec/schemas/` |
| `afdns.store` | SQLite schema, transactions, indexes, idempotency | `docs/architecture.md` |
| `afdns.registry` | Org admission, publish, discovery, memo, grant, revocation, audit | `docs/architecture.md` §4 |
| `afdns.memo` | Memo state machine and narrowing rules | `spec/memo.md` §3 |
| `afdns.grant` | Grant claims, issuance, verification, replay | `spec/grant.md` |
| `afdns.revocation` | Signed lists, versions, delisting effects | `spec/revocation.md` |
| `afdns.audit` | Append-only events | `spec/protocol.md` §11 |
| `afdns.tools` | One method per MCP tool; actor resolution | `spec/mcp.md` |
| `afdns.mcp_server` | MCP 2.x Streamable HTTP and stdio server | `spec/mcp.md` |
| `afdns.http_api` | FastAPI binding from `spec/openapi.yaml` | `spec/openapi.yaml` |
| `afdns.client` | Python HTTP client for buyers, sellers, hosts | `docs/development.md` |
| `afdns.cli` | Init, seed, serve, mcp, demo, publish, search, resolve | `docs/development.md` §4 |

## Process shape

One Python process can serve both bindings:

```
uvicorn / AFDNS serve
  ├── /mcp        MCP 2.x Streamable HTTP (stateless, JSON response)
  ├── /v1/*       FastAPI control-plane routes
  ├── /.well-known/afdns/jwks.json
  └── SQLite      WAL, one database per deployment
```

The registry is the only writer. The MCP tools and HTTP routes are thin
adapters over `Registry`; neither holds state between requests.

## Flows

### Publish

```
CLI / admin
  -> Registry.publish_manifest
     -> validation.validate_manifest
     -> org + key + delegation checks
     -> canonical.digest(manifest)
     -> crypto.sign_jws(manifest, org key)
     -> store manifest envelope, pointer, index fields
     -> audit manifest.published
```

The CLI is the admin surface in this draft. There is no public publish route.

### Discover

```
Buyer -> HTTP GET /v1/agents | MCP search_agents
      -> Registry.search_agents
         -> SQLite filters (query, capability, protocol, type, org, price)
         -> visibility + revocation + expiry filter
         -> deterministic order, opaque cursor
      -> items with digest, ttl_ms, agent_ref
Buyer -> resolve
      -> pointer lookup, envelope fetch, signature/digest/revocation check
```

### Consent and grant

```
Buyer -> request_connection -> signed memo (state sent)
Seller -> get_memo -> respond_to_memo accept/counter
Buyer -> issue_grant(cnf) -> root-signed JWT, memo state grant_issued
Seller -> verify_grant -> signature, aud, agent, exp, cnf, revocation, replay
Buyer/Seller -> report_connection -> audit event
```

### Revoke

```
Buyer | Seller | Root -> revoke_grant
  -> revocation entry, grant status revoked, list version bump
  -> signed list with 30 s TTL
Seller -> GET /v1/revocations | SDK -> verify signature/version
```

## Persistence

SQLite tables:

- `orgs`, `org_keys`, `root_keys`, `agents`, `agent_peers`
- `manifests` (envelope + canonical manifest), `meta` (index version)
- `memos`, `memo_events`
- `grants`, `grant_uses`
- `revocations`, `revocation_versions`
- `audit_events`
- `idempotency`

Private keys are stored in the database in this development build. That is a
deliberate local-dev trade-off, not a production design. Production moves root
keys to an HSM/KMS and org keys to the organization.

## Trust boundaries in this build

| Boundary | Implemented | Not implemented |
|---|---|---|
| Caller to control plane | Bearer token mapped to one org | OAuth 2.1 authorization server, mTLS |
| Org to root | Manifest signature and schema checks | Namespace DNS proof, external admission review |
| Root to seller | Signed grant, JWKS, revocation list | Edge signers, transparency log |
| Buyer to seller | `cnf` binding and DPoP verification helper | Enforced TLS client certs |
| Root operator | Dev admin token | HSM, threshold signing, separation of duties |
| Privacy | No payload storage, pseudonymous `user_ref` | DPDP retention automation |

## Deliberate limits

- No message relay, payload inspection, or model runtime.
- No payment rail; UAP is metadata only.
- No edge cache; reads hit SQLite directly.
- No load or scale claim; see `experiments/RESULTS.md`.
- SQLite is single-node. The multi-region design in `docs/architecture.md` is
  not implemented.

## Tests and experiments

- `tests/test_core.py` — canonicalization, crypto, schemas.
- `tests/test_registry.py` — registry state machines and trust rules.
- `tests/test_mcp.py` — MCP tool catalog and flows.
- `tests/test_http.py` — OpenAPI routes, auth, errors, request stats.
- `tests/test_spec_sync.py` — packaged schemas match `../spec/schemas`.
- `experiments/` — request counts, latency percentiles, concurrency probes.
