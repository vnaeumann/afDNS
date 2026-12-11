# Product Requirements — afDNS

| Field | Value |
|---|---|
| Document | Product requirements |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Draft for review; reference implementation in `../impl/` |
| Related | `architecture.md`, `../spec/protocol.md`, `governance.md` |

## 1. Problem

Agent integration is still bilateral and bespoke. Each organization publishes
agents in a different form: A2A Agent Cards, MCP servers, ARD catalogs, or plain
HTTP APIs. A buyer that wants to use an agent from another organization has to
find it, understand its metadata, negotiate access, exchange credentials,
verify identity, and keep an audit trail. With N organizations and M agents,
that becomes N×M integration work, and every pair invents its own consent
record.

Existing discovery work helps an agent be found. It does not provide a common
consent and authorization record for a connection across organizational
boundaries. Existing API gateways handle one protocol family and assume the
participants already know each other.

The operational gap:

- no common manifest across A2A, MCP, ARD, and HTTP;
- no standard memo that records what the buyer asked for and what the seller
  approved;
- no short-lived, audience-bound grant that a seller can verify locally;
- no common revocation and delisting signal;
- no authorization audit that answers who connected to whom, when, and under
  which policy;
- stale metadata with no agreed freshness and digest rules.

## 2. Users and roles

| Role | Needs | What they see |
|---|---|---|
| **Organization administrator** | Publish agents, manage keys, approve connections, delist agents | Org console, memo inbox, policy, audit |
| **Agent developer** | Publish a manifest, expose an A2A/MCP/HTTP endpoint, verify grants | SDK, MCP server, manifest schema, local registry |
| **Buyer agent** | Search, resolve, request a connection, receive a grant | MCP tools, client SDK |
| **Seller agent** | Verify a grant, enforce scope, report completion | Client SDK, JWKS/revocation endpoint |
| **Auditor / compliance** | Trace who used which agent, when, under which policy | Audit query, event export |
| **Root operator** | Admit organizations, operate keys, handle delisting and appeals | Admin API, HSM, transparency log |
| **Enterprise platform team** | Run afDNS privately for internal agents | Dev registry, local deployment, telemetry gateway (later) |

## 3. Use cases

| ID | Use case | Outcome |
|---|---|---|
| UC-01 | Organization publishes an agent | Signed manifest is indexed; digest and pointer are visible |
| UC-02 | Buyer searches by capability and protocol | Ranked-neutral list of matching agents with manifest digests |
| UC-03 | Buyer resolves an agent | Buyer receives the signed manifest and endpoint metadata |
| UC-04 | Buyer requests a connection | Structured memo is created and routed to the seller |
| UC-05 | Seller reviews a memo | Seller accepts, denies, or counters with narrower scope or TTL |
| UC-06 | Seller accepts | afDNS issues a short-lived session grant bound to the approved terms |
| UC-07 | Buyer connects | Buyer presents the grant directly to the seller; seller verifies locally |
| UC-08 | Either party revokes | Grant is marked revoked; revocation list propagates within the target window |
| UC-09 | Organization rotates or compromises a key | Old key is revoked; manifests signed by it are no longer trusted |
| UC-10 | Root operator delists an organization | Delegation and index entries are removed; grants are revoked; audit remains |
| UC-11 | Auditor queries events | Returns memo, grant, revocation, and connection events without payloads |
| UC-12 | Enterprise runs privately | Same protocol, local registry, tenant-controlled user IDs |
| UC-13 | Buyer uses its own LLM | Seller exposes tools or prompts; buyer orchestrates with its own model |
| UC-14 | Seller reports completion | Receipt hash and outcome status are recorded for audit and disputes |

## 4. Scope

### In scope

- Organization registry and delegation.
- Signed, content-addressed agent manifests.
- Discovery and resolution across A2A, MCP, ARD, and HTTP metadata.
- Structured connection memo and consent.
- Entitlement and session grants.
- Grant verification, revocation, and delisting.
- Authorization audit and receipt metadata.
- MCP server/client interface.
- Local single-node registry for development and private deployments.
- Protocol schemas, examples, and conformance tests.

### Out of scope

- Message transport, sessions, and payload inspection.
- Payments, settlement, escrow, refunds, GST, chargebacks, and wallets.
- Marketplace ranking, advertising, and sponsored placement.
- Agent runtime, model hosting, and model routing.
- Production load and scale claims.
- Final namespace and DNS profile.
- Quality guarantees for seller agents.
- Legal arbitration of commercial disputes.

## 5. Functional requirements

### Registry and identity

| ID | Level | Requirement |
|---|---|---|
| FR-01 | MUST | The root registry assigns an opaque `org_id` to each admitted organization. |
| FR-02 | MUST | An organization may publish one or more agents under its delegated namespace or index entry. |
| FR-03 | MUST | Each agent has an opaque `agent_id` scoped to the organization. |
| FR-04 | MUST | The root registry verifies organization control of its namespace or domain before delegation. |
| FR-05 | MUST | The root registry records an organization public key or key reference for manifest verification. |
| FR-06 | SHOULD | The registry publish a signed delegation record that clients can cache. |

### Manifest

| ID | Level | Requirement |
|---|---|---|
| FR-10 | MUST | A manifest is signed by the organization and addressed by a SHA-256 digest over its canonical bytes. |
| FR-11 | MUST | A manifest declares `agent_id`, `org_id`, display name, description, service type, execution model, protocols, capabilities, and freshness. |
| FR-12 | MUST | Each protocol entry declares its type, endpoint or card URL, and authentication scheme. |
| FR-13 | MAY | A manifest declares price in UAP, SLA, data classes, model policy, and support contact. |
| FR-14 | MUST | The registry stores a pointer and normalized index fields, not an unsigned copy that can diverge from the signed manifest. |
| FR-15 | SHOULD | Manifests be immutable per digest; updates publish a new digest. |

### Discovery

| ID | Level | Requirement |
|---|---|---|
| FR-20 | MUST | A buyer can search by text, capability, protocol, service type, organization, and freshness. |
| FR-21 | MUST | Search results include the manifest digest and a stable agent reference. |
| FR-22 | MUST | A buyer can resolve an agent reference to its signed manifest and endpoint metadata. |
| FR-23 | MUST | Discovery responses declare cacheability with `ttlMs` (MCP) or HTTP cache headers. |
| FR-24 | SHOULD | Search results be deterministic for the same query and index version. |
| FR-25 | MUST | Discovery never returns a manifest whose signature or delegation has been revoked. |

### Memo and consent

| ID | Level | Requirement |
|---|---|---|
| FR-30 | MUST | A connection request creates a memo with buyer, seller, agents, purpose, scopes, data classes, requested TTL, call cap, and price acknowledgement. |
| FR-31 | MUST | The buyer signs the request; the seller signs the acceptance or counter-offer. |
| FR-32 | MUST | A memo moves through `draft → sent → viewed → accepted → grant_issued → active`; `countered` branches back to `accepted`; `completed`, `failed`, `denied`, `expired`, and `revoked` are terminal. |
| FR-33 | MUST | A grant is issued only after an accepted memo or an explicit auto-approval policy. |
| FR-34 | SHOULD | Repeat pairs with pre-approved scopes auto-approve, while still recording the memo. |
| FR-35 | MUST | A seller may narrow scope or TTL in a counter-offer; the buyer must accept the narrowed terms. |
| FR-36 | MUST | Memo terms are immutable once accepted; changes create a new memo version. |

### Grants

| ID | Level | Requirement |
|---|---|---|
| FR-40 | MUST | A session grant is a signed JWT with `iss`, `sub`, `aud`, `agent_id`, `scope`, `memo_id`, `grant_id`, `jti`, `iat`, `exp`, and `cnf`. |
| FR-41 | MUST | The default grant TTL is one hour; the maximum is 24 hours and requires explicit seller approval. |
| FR-42 | MUST | The seller verifies signature, audience, expiry, replay, proof-of-possession, and revocation locally. |
| FR-43 | MUST | A grant is bound to one seller organization and one agent; it is not a global bearer token. |
| FR-44 | MUST | Revoking a memo or grant invalidates future use; existing use is bounded by the grant TTL and the seller's enforcement. |
| FR-45 | SHOULD | High-value grants support introspection as an alternative to local verification. |

### Revocation and delisting

| ID | Level | Requirement |
|---|---|---|
| FR-50 | MUST | The registry publishes a signed revocation list with a version and short TTL. |
| FR-51 | MUST | Revocation covers grants, organization keys, agent entries, and organization delegations. |
| FR-52 | MUST | Delisting an organization removes its delegation and index entries and revokes outstanding grants. |
| FR-53 | MUST | Revocation and delisting never delete audit records. |
| FR-54 | SHOULD | A seller can fetch the revocation list or receive a push notification. |

### Audit

| ID | Level | Requirement |
|---|---|---|
| FR-60 | MUST | Every memo, grant, revocation, and delisting event is recorded with `event_id`, timestamp, actor org, target org, agent, and decision. |
| FR-61 | MUST | The audit record includes `user_ref` when the deployment supplies one; it never includes payloads. |
| FR-62 | MUST | Audit records are append-only and tamper-evident. |
| FR-63 | SHOULD | Audit queries support time range, org, agent, memo, grant, and action filters. |

### MCP interface

| ID | Level | Requirement |
|---|---|---|
| FR-70 | MUST | The afDNS MCP server exposes search, resolve, request connection, memo read/respond, issue grant, verify grant, revoke grant, and report connection. |
| FR-71 | MUST | The MCP server uses Streamable HTTP and per-request metadata; it does not depend on transport sessions. |
| FR-72 | MUST | List and read results carry cache hints; grants are never cached. |
| FR-73 | SHOULD | Consent that needs a human uses MCP multi-round-trip `input_required`. |

## 6. Non-functional requirements

| Area | Requirement |
|---|---|
| **Security** | Signed manifests, audience-bound grants, proof-of-possession, short TTLs, revocation, least privilege. |
| **Privacy** | No payloads; pseudonymous `user_ref` in the shared root; raw user IDs only in tenant deployments. |
| **Availability** | No new connection when the root is unavailable; cached manifests and unexpired grants continue. |
| **Latency** | Discovery should be cacheable. Grant issuance should not require a central database write in the hot path. Targets are not claimed until measured. |
| **Interoperability** | A2A, MCP, ARD, and HTTP metadata; no payload translation. |
| **Observability** | Structured events for memo, grant, revocation, and connection; trace context propagation. |
| **Retention** | 90 days hot for memos and audit; essential event record retained longer; no payload. |
| **Compatibility** | Spec and implementations version independently with a compatibility matrix. |
| **Portability** | Python reference implementation; protocol artifacts are language-neutral. |

## 7. Success measures

No load or scale claims in this draft. The first measures are functional:

1. A new organization can publish a signed manifest and resolve it by agent
   reference.
2. A buyer can search across at least two protocol types and receive the
   correct digest.
3. A memo can be requested, countered, accepted, and converted into a grant.
4. A seller can verify the grant locally and reject a wrong audience, expired
   grant, replayed `jti`, or revoked key.
5. Revoking a grant is visible to the seller within the documented window.
6. Delisting an organization removes its entries and invalidates its grants,
   while the audit record remains queryable.
7. The same flow works against a local registry with no central service.
8. Every decision in `docs/explanations/` has a documented alternative and
   trade-off.

Status: the reference implementation in [`../impl/`](../impl/) exercises
measures 1–8 with automated tests. No load, availability, or adoption measure is
claimed.

Later measures, not claimed now:

| Layer | Measure | Claim status |
|---|---|---|
| Correctness | Functional tests 1–8 pass; negative cases reject | Required before pilot |
| Freshness | Pointer age at resolve; revocation propagation p95 | Measure in pilot |
| Latency | Search p95, resolve p95, grant issue p95, seller verify p95 | Measure in pilot |
| Availability | Resolve success and grant issuance success, by region | Measure in pilot |
| Safety | Replay, wrong-audience, expired-grant, and stale-list refusals | Required before pilot |
| Operations | Cache hit ratio, `kid` miss rate, rotation duration, audit export lag | Measure after pilot |
| Adoption | Time to first connection; memo-to-grant conversion; denial rate by reason | Measure after pilot |

Report percentiles with the population and window. Report control-plane latency
separately from seller latency. No number is a commitment until the operator
publishes it in a service description.

## 8. Acceptance criteria for the documentation phase

1. The manifest, memo, and grant schemas validate against JSON Schema 2020-12.
2. The protocol document defines success and error behavior for each MCP tool
   and HTTP endpoint.
3. The threat model covers key compromise, grant replay, stale metadata,
   delisting abuse, and cross-tenant access.
4. The governance document defines admission, delisting, appeal, and key
   custody.
5. The explanations folder records the rejected alternative for every major
   decision.
6. No document claims production scale, payment support, or DAWN adoption.

Status: all six criteria are met by this draft and the `impl/` reference build.
The build adds 98 tests and an experiment report; it does not change the
documentation-phase scope.

## 9. Open decisions

This table is the register for cross-cutting product and governance decisions;
normative and submission-specific open questions stay in their own documents.

| ID | Decision | Current position |
|---|---|---|
| OQ-01 | Namespace: delegated `org.afdns` vs org-owned DNS indexed by afDNS | Deferred; dev uses `org.afdns.test` and opaque IDs |
| OQ-02 | Long-term root governance | NPCI operates initially; independent body later |
| OQ-03 | DAWN submission scope | Provisional: discovery and delegation profile first |
| OQ-04 | Root key custody | NPCI alone now; threshold and separate operator later |
| OQ-05 | Ranking and marketplace | Out of scope; neutral retrieval only |
| OQ-06 | Payment rail | Out of scope; UAP is a placeholder |
| OQ-07 | Production retention schedule | 90 days hot proposed; legal review required |
| OQ-08 | Grant verification default | Local JWKS default; introspection per risk tier undecided |
| OQ-09 | Edge signer delegation | Undecided: may a regional signer issue without a central write? |
| OQ-10 | Entitlement lifetime | 24-hour cap is in tension with repeat-pair use; undecided |
| OQ-11 | Appeal panel composition | Light initial panel; multi-stakeholder later |
| OQ-12 | Fee schedule | Not set; no per-query fee in the protocol |
| OQ-13 | Root transparency log format | Required; format not chosen |
