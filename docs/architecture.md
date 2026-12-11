# Architecture — afDNS

| Field | Value |
|---|---|
| Document | Reference architecture |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Draft; reference implementation in `../impl/` |
| Related | `prd.md`, `../spec/protocol.md`, `threat-model.md` |

## 1. Architectural intent

afDNS is a **control plane** for agent discovery, consent, and connection
authorization. It is not a data plane. Organizations keep their agents, their
protocols, their endpoints, their sessions, and their payloads. afDNS indexes
signed manifests, brokers a structured memo, issues a short-lived grant after
the seller accepts, and records the authorization event.

The design has four properties:

- one metadata contract across A2A, MCP, ARD, and HTTP;
- one consent record before any credential is issued;
- one grant format that sellers verify locally;
- one delegation root that can delist an organization but does not control its
  agents.

The design goal is **correct authorization under failure**, not production
scale. No load or throughput claim is made in this draft.

### 1.1 What kind of system this is

afDNS borrows DNS's read path, not its authority model. Delegation, signed
records, content addressing, TTLs, negative answers, and edge caching come from
DNS. Per-connection authorization does not.

| Layer | DNS-like? | Why |
|---|---|---|
| Namespace delegation | Yes | An organization publishes under a delegated name, not another's |
| Signed records and caching | Yes | Any replica can serve; the client verifies |
| Negative answers | Yes | Revoked and not-found results are cacheable with short TTLs |
| Per-query authorization | No | A DNS root does not decide whether a query is allowed |
| Consent and audit | No | DNS has no negotiated terms and no decision record |
| Revocation status | Partly | OCSP/CRL is the closer model: signed status with bounded staleness |
| Session grants | No | Closer to a short-lived OAuth access token with proof of possession |

The honest summary: DNS-shaped discovery, X.509-style delegation and key
registry, OCSP-style revocation, OAuth-style short-lived credentials, and a
consent ledger on top. "DNS for agents" is useful for the read path and
misleading for the write path. See
[`explanations/006-dns-comparison.md`](explanations/006-dns-comparison.md).

## 2. System context

Interactive diagram: [`../diagrams/afdns-architecture.html`](../diagrams/afdns-architecture.html)
(source: [`../diagrams/afdns-architecture.json`](../diagrams/afdns-architecture.json)).
Implementation map: [`../diagrams/afdns-implementation.html`](../diagrams/afdns-implementation.html).

```
Organization A                                 Organization B
  ┌─────────────────────────┐                   ┌─────────────────────────┐
  │ local directory          │                   │ local directory          │
  │ A2A / MCP / ARD / HTTP   │                   │ A2A / MCP / ARD / HTTP   │
  │ agent manifests          │                   │ agent manifests          │
  └───────────┬─────────────┘                   └───────────┬─────────────┘
              │ publish signed manifest                      │ publish signed manifest
              ▼                                              ▼
       ┌──────────────────────────────────────────────────────────┐
       │                    afDNS root registry                    │
       │  delegation · namespace · manifest index · policy         │
       │  memo · entitlement · session grant · revocation · audit  │
       │  edge cache · MCP server · admin API                      │
       └───────────┬───────────────────────────────┬──────────────┘
                   │ search / resolve / memo / grant│
                   ▼                               ▼
             Buyer agent                     Seller agent
                   └──── direct A2A/MCP/HTTP ──────┘
                         seller-controlled session
```

afDNS never sits on the payload path. The buyer resolves the seller, obtains a
grant, and connects to the seller's endpoint directly.

## 3. Planes and responsibilities

| Plane | Owner | Responsibilities |
|---|---|---|
| **Trust** | afDNS root | Organization admission, namespace delegation, key registry, revocation, delisting |
| **Discovery** | afDNS root + edge cache | Signed manifest index, search, resolve, freshness, digests |
| **Consent** | afDNS root | Memo, counter-offer, acceptance, auto-approval policy, audit |
| **Authorization** | afDNS root + edge signer | Entitlement, session grant, revocation list |
| **Data** | Organizations | Endpoint, protocol, session, payload, model, quality |
| **Telemetry** | Tenant gateway (later) | Usage metering, chargeback, local enforcement |

## 4. Components

| Component | Responsibility | Must not do |
|---|---|---|
| **Org registry** | Admit organizations, record keys, delegate namespaces, delist | Store payloads or agent runtime state |
| **Manifest index** | Normalize metadata, store pointers and digests, search | Serve an unsigned copy as authoritative |
| **Resolver** | Return the signed manifest, endpoint metadata, freshness, revocation status | Translate between runtime protocols |
| **Policy store** | Per-pair rules, scopes, quotas, auto-approval, rate limits | Grant access without a memo or an explicit auto-approval rule |
| **Memo service** | Create, route, counter, accept, deny, expire | Hide terms from either party |
| **Grant service** | Issue entitlements and session grants, bind proof-of-possession | Cache grants or issue global bearer tokens |
| **Revocation service** | Publish signed revocation lists, key revocation, delisting | Delete audit records |
| **Audit service** | Append-only events, queries, receipt hashes | Ingest payloads or raw attachments |
| **Edge cache** | Cache manifests, search results, revocation lists with explicit TTLs | Cache grants |
| **MCP adapter** | Expose discovery, memo, grant, revoke, report as MCP tools | Depend on transport sessions |
| **Admin API** | Onboarding, key rotation, delisting, audit export | Be reachable by agents without strong auth |

## 5. Core objects

| Object | Key | Purpose |
|---|---|---|
| `Organization` | `org_id` | Admitted participant, namespace delegation, keys, status |
| `Agent` | `(org_id, agent_id)` | A published service, current manifest digest, status |
| `Manifest` | `digest` | Signed, immutable metadata document |
| `Memo` | `memo_id` | Structured connection request and consent record |
| `Entitlement` | `entitlement_id` | Optional pre-approved policy for repeat pairs |
| `Grant` | `grant_id`, `jti` | Short-lived credential for one seller and agent |
| `Revocation` | `revocation_id` | Grant, key, agent, or organization invalidation |
| `Event` | `event_id` | Append-only authorization audit record |

The data model is specified in `../spec/protocol.md`; storage is deliberately
not prescribed beyond the integrity rules.

### 5.1 Metadata the root holds

The root holds authorization metadata, never content: organization records and
keys; manifest fields and digests; normalized index fields; memo terms and
decisions; entitlements; grant claims; revocation entries; audit events.

It does not hold payloads, prompts, model output, attachments, raw user IDs, or
free-text business content. `purpose` is bounded, and `reason_code` is a
category rather than a narrative.

The sensitive asset is the connection graph: which organization asked which
other organization for which capability, how often, and what was decided. That
is commercially revealing even with opaque identifiers, so retention, tenant
scoping, and access control apply to it as data, not as logs.

## 6. Flows

### 6.1 Publish

```
Org admin -> Admin API: publish manifest (signed)
Admin API -> Org registry: verify org status, key, namespace
Admin API -> Manifest index: verify signature, digest, schema
Manifest index -> Audit: manifest.published
Manifest index -> Edge cache: invalidate pointer
```

The organization hosts the canonical manifest. afDNS stores the digest,
normalized index fields, and a pointer. If the pointer and digest disagree, the
manifest is rejected.

### 6.2 Search and resolve

```
Buyer agent -> MCP: search_agents(query)
MCP -> Manifest index: query normalized fields
Manifest index -> Buyer: results + digest + ttlMs
Buyer agent -> MCP: resolve_agent(agent_ref)
MCP -> Resolver: fetch pointer, verify signature, check revocation
Resolver -> Buyer: signed manifest + endpoint metadata + freshness
```

Search results are cacheable for a short TTL. Manifests are content-addressed
and cacheable for longer. Grants are never cacheable.

### 6.3 Memo and consent

```
Buyer -> afDNS: request_connection(agent, purpose, scopes, ttl, max_calls)
afDNS -> Buyer: memo_id, state=sent
afDNS -> Seller: memo notification (inbox, webhook, MCP notification)
Seller -> afDNS: accept | deny | counter
afDNS -> Buyer: accepted terms or counter
Buyer -> afDNS: accept counter (if any)
afDNS -> Audit: memo.accepted, memo.denied, memo.expired
```

A memo is always recorded. A repeat pair may auto-approve through a policy
rule, but the auto-approval and its policy version are recorded. A grant is
issued only after acceptance.

### 6.4 Grant and connection

```
afDNS -> Buyer: session grant (JWT, aud=seller, exp, cnf, scope)
Buyer -> Seller: direct A2A/MCP/HTTP + grant
Seller -> Seller: verify signature, aud, exp, jti, cnf, revocation
Seller -> Buyer: session established
Buyer/Seller -> afDNS: connection/receipt event (async)
```

The seller verifies locally against afDNS JWKS and a signed revocation list.
High-value grants may introspect instead. The seller's enforcement is the
boundary; afDNS cannot see whether the seller honored the scope.

### 6.5 Revocation and delisting

```
Buyer | Seller | afDNS -> Revocation: revoke(grant_id | key | agent | org)
Revocation -> Audit: revocation.published
Revocation -> Edge cache: publish signed list, short TTL
Seller -> Revocation: fetch list / receive notification
```

Delisting removes the organization's delegation and index entries, revokes
outstanding grants, and preserves audit. The organization's agents remain on
its own infrastructure but are unreachable through afDNS.

### 6.6 Endpoint change

```
Org -> Admin API: publish new manifest, same agent_id, new endpoint, new digest
Admin API -> Manifest index: verify, move pointer atomically
Manifest index -> Audit: manifest.updated
Manifest index -> Edge cache: invalidate pointer
Buyer -> Resolver: revalidate before next connection (60 s pointer TTL)
```

The pointer moves; the old digest remains fetchable until expiry or revocation.
Live sessions are unaffected because afDNS is not on the payload path. A
compromised endpoint is not a rotation: revoke the agent or key, which removes
it from discovery and invalidates outstanding grants.

## 7. Trust boundaries

| Boundary | Data crossing | Control | Residual risk |
|---|---|---|---|
| Org → afDNS | Manifest, memo terms, keys, usage events | Org auth, schema validation, signature | Malicious metadata, key compromise |
| afDNS → org | Delegation, policy, grant, revocation | Signed responses, pinned keys | Root compromise, stale revocation |
| Buyer → seller | Grant, task, payload | Grant verification, seller policy | Seller misbehavior, payload leak |
| afDNS operator → data | Metadata, memo, audit | Minimization, retention, access control | Insider access, commercial graph |
| Tenant → private registry | Raw user IDs, usage | Tenant control | Tenant misconfiguration |

The shared root never needs payloads. It does need enough metadata to route and
audit. That metadata is commercially sensitive even when it is not personal
data.

## 8. Deployment

### 8.1 Development

Single process, single-node registry, SQLite, local keys, no TLS, `.test`
names. Used by `afdns-dev-registry` and the examples.

### 8.2 Initial operated deployment

- Regional read replicas behind anycast or a CDN.
- A write leader per region, replicated through a consensus log.
- HSM/KMS for root and grant signing keys.
- Edge signers with delegated, short-lived keys for grant issuance.
- Signed revocation list at the edge.
- Admin API isolated from the public control-plane API.
- Audit log append-only, exported to cold storage.

### 8.3 Degraded mode

| Failure | Behavior |
|---|---|
| Root read path down | Cached manifests and search results continue until TTL |
| Grant signer down | Pre-approved pairs may use a delegated edge signer until its key expires; new pairs fail |
| Revocation service down | Sellers keep the last signed list; grants expire by TTL; high-risk sellers fail closed |
| Key compromise | Root revokes the key, publishes a new list, and rotates; clients must refresh |
| Region partition | Writes fail over to the leader; reads continue locally; no split-brain grants |

No new connection is guaranteed when the control plane is unavailable. That is
an explicit trade-off, not a hidden failure.

## 9. Failure modes

| Failure | Detection | User impact | Mitigation |
|---|---|---|---|
| Stale manifest | Digest mismatch, TTL expired | Buyer sees an old endpoint or capability | Short pointer TTL, digest verification, revalidate |
| Revoked grant accepted | Seller's list stale | Unauthorized use until TTL | Short grant TTL, list TTL, emergency denylist |
| Memo race | Duplicate request, concurrent accept | Two grants or none | Idempotency key, state machine, unique constraint |
| Grant replay | Same `jti` reused | Unauthorized repeat | `jti` replay cache, DPoP/mTLS, short exp |
| Key compromise | Signature anomaly, revocation | Forged manifests or grants | HSM, threshold signing, rotation, transparency log |
| Delisting abuse | Appeal | Org loses reachability | Published reasons, appeal, audit |
| Root outage | Health checks | New connections fail | Multi-region, edge signers, cached reads |
| Cross-tenant leak | Audit anomaly | Data exposure | Tenant isolation, scoped queries, tests |
| Metadata poisoning | Review, signature | Wrong discovery result | Org verification, manifest review, report flow |

## 10. Scaling model

The scaling problem is not uniform:

- **Reads** (search, resolve, manifest fetch) dominate volume and are cacheable.
  Use CDN/edge, ETags, TTLs, and signed responses.
- **Writes** (publish, update, revoke, delist) are rare and consensus-bound.
- **Grants** are the hot write path. Do not put a central database write on
  every connection. Use cached per-pair policy and delegated edge signers.

The DNS analogy applies to reads, delegation, and signed zone-like data. It does
not apply to per-connection authorization. See
`explanations/006-dns-comparison.md`.

No load test or SLO claim is made in this draft. The test plan defines the
functional, contract, security, and failure tests; load testing is deferred.

### 10.1 Representation and size

Metadata is small next to payloads, so clarity wins first. The useful levers,
in order: reference by digest instead of inlining; delta responses for
revocation and index changes; canonical omission of defaults; short opaque IDs
and integer timestamps; binary encodings (CBOR, Protobuf) where measured size
matters; HTTP compression; Bloom filters for very large revocation sets.

Two limits are not negotiable: never truncate a signature or a digest below 128
bits of security, and never change the canonical bytes after signing.

## 11. Alternatives considered

| Alternative | Why rejected |
|---|---|
| Central message relay | Concentrates payloads, privacy, latency, and regulatory scope |
| Full OAuth authorization server for every seller | Honeypot, central consent UI, refresh-token surface |
| Peer-to-peer mesh without a root | N×M integration, no common memo/grant/audit, stale views |
| API gateway only | One protocol, no cross-org discovery, no common consent record |
| Blockchain registry | Cost and governance without a requirement |
| Global reputation score | Gameable, stale, and outside the control-plane scope |

The detailed reasoning is in `explanations/`.

## 12. Open decisions

Tracked in [`prd.md`](prd.md) §9. Architecture-relevant rows: OQ-01
(namespace), OQ-04 (root key custody), OQ-08 (grant verification), OQ-09 (edge
signer delegation).

## 13. Reference implementation

The runnable build is in [`../impl/`](../impl/), with the module map in
[`../impl/ARCHITECTURE.md`](../impl/ARCHITECTURE.md). It is a single-node
development registry, not the operated root.

| Component | Implementation | Status |
|---|---|---|
| Org registry and keys | `impl/src/afdns/registry.py`, `store.py` | Implemented |
| Manifest index and resolver | `impl/src/afdns/registry.py` | Implemented |
| Memo service | `impl/src/afdns/registry.py`, `memo.py` | Implemented |
| Grant service | `impl/src/afdns/registry.py`, `grant.py` | Implemented |
| Revocation service | `impl/src/afdns/registry.py`, `revocation.py` | Implemented |
| Audit service | `impl/src/afdns/registry.py`, `audit.py` | Implemented |
| MCP adapter | `impl/src/afdns/mcp_server.py`, `tools.py` | Implemented |
| HTTP binding | `impl/src/afdns/http_api.py` | Implemented |
| Admin API | `impl/src/afdns/cli.py` | Local CLI; no network admin API |
| Edge cache | — | Not implemented |
| HSM/KMS and root key custody | — | Not implemented |
| Multi-region, edge signers, transparency log | — | Not implemented |

Verification: 98 tests in `impl/tests/`; request counts and latency in
[`../impl/experiments/RESULTS.md`](../impl/experiments/RESULTS.md). The local
implementation keeps keys in SQLite and runs one writer; those are explicit
development limits, not production claims.
