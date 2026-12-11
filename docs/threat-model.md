# Threat Model — afDNS

| Field | Value |
|---|---|
| Document | Threat model |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Draft; reference implementation in `../impl/`; not audited |
| Related | `architecture.md`, `../spec/security.md`, `governance.md` |

## 1. Scope and non-goals

This threat model covers the afDNS control plane: organization registry,
manifest index, discovery, memo, entitlement, grant, revocation, audit, and the
MCP interface.

It does not cover:

- the security of a seller's agent, model, or payload;
- the security of a buyer's agent or model;
- payment fraud, settlement, or refunds;
- the internal security of an organization's infrastructure;
- denial-of-service at internet scale, beyond the control-plane mitigations
  listed here.

Those are real risks, but they belong to the organizations or to a separate
payment system.

## 2. Assets

| Asset | Why it matters |
|---|---|
| Root signing key | Compromise lets an attacker forge delegations and grants |
| Organization signing keys | Compromise lets an attacker publish malicious manifests |
| Manifest integrity | Buyer chooses the wrong agent or endpoint |
| Memo terms | Consent, scope, price, and liability record |
| Grant validity | Unauthorized access to a seller's agent |
| Revocation state | Revoked access continues if stale |
| Audit log | Disputes, compliance, and incident reconstruction |
| Connection graph | Commercial sensitivity: who talks to whom |
| Availability | New connections fail when the control plane is down |

## 3. Actors

| Actor | Capability | Trust |
|---|---|---|
| Honest organization | Publishes manifests, approves memos | Authenticated, not trusted for quality |
| Malicious organization | Publishes poisoned manifests, over-broad claims | Authenticated, adversarial |
| Compromised organization key | Signs malicious manifests or memos | Must be revocable |
| Malicious buyer agent | Replays grants, exceeds scope | Authenticated, adversarial |
| Malicious seller agent | Ignores grant scope, leaks data | Authenticated, adversarial |
| Network attacker | Intercepts, replays, tampers | Untrusted |
| Root insider | Reads metadata, changes policy | Privileged, audited |
| Root key thief | Forges root artifacts | Catastrophic |
| Tenant administrator | Controls raw user IDs in a private deployment | Privileged within tenant |

## 4. Trust boundaries

| Boundary | Threat | Control |
|---|---|---|
| Org → root | Malicious manifest, forged key, oversized payload | Signature, schema validation, size limits, key registry |
| Root → org | Forged delegation, stale revocation, tampered grant | Signed responses, JWKS pinning, short TTLs, transparency log |
| Buyer → seller | Grant theft, replay, scope escalation | Audience binding, DPoP/mTLS, `jti`, short expiry, seller enforcement |
| Root operator → metadata | Insider access, commercial use | Minimization, role-based access, retention, audit |
| Tenant → private root | Cross-tenant access, raw PII exposure | Tenant isolation, `user_ref`, scoped queries |

## 5. Threats and mitigations

### T-01 Manifest poisoning

An organization publishes a manifest with false capabilities, a malicious
endpoint, or instructions aimed at the model.

**Mitigations:** the organization signs the manifest; the root verifies the
signature and schema but does not certify claims; the buyer sees the
organization identity and digest; the endpoint is fetched over TLS; the buyer
may require attestations. Tool descriptions and results remain untrusted input
at the agent layer.

**Residual:** the root cannot prove that a seller's claims are true. The buyer
must apply its own trust policy.

### T-02 Stale metadata

A cached manifest points at a retired endpoint or an old capability.

**Mitigations:** immutable manifests by digest; short TTL on the name-to-digest
pointer; `ETag`/`If-None-Match`; `ttlMs` in MCP; clients revalidate before a new
connection; orgs publish a new digest on change.

**Residual:** a client that ignores TTL can use stale data. The protocol cannot
force a client to revalidate.

### T-03 Impersonation

An attacker publishes an agent under another organization's name.

**Mitigations:** namespace delegation verified before admission; org key
registry; signed delegation; manifest signature checked against the delegated
key; display name is not identity.

**Residual:** a compromised org key can impersonate that org until revocation.

### T-04 Grant theft and replay

An attacker steals a grant and reuses it.

**Mitigations:** `aud` bound to one seller and agent; short `exp`; `jti` replay
cache at the seller; `cnf` proof-of-possession with DPoP or mTLS; revocation
list; introspection for high-value grants.

**Residual:** a bearer grant without proof-of-possession is replayable. Do not
issue one.

### T-05 Confused deputy

A seller acts with its own broad privileges on behalf of a buyer that should
not have them, or a proxy is tricked into forwarding a token.

**Mitigations:** the seller authorizes against the grant's `sub`, `scope`, and
`aud`, not against a global service identity; no token passthrough; the seller
uses its own upstream credential; per-pair policy at the root; memo records the
purpose.

**Residual:** a seller with a bad authorization implementation can still exceed
the grant. The root cannot inspect the seller's code.

### T-06 Memo forgery or race

An attacker creates a fake acceptance, or two accepts produce two grants.

**Mitigations:** buyer and seller signatures; memo state machine; unique
constraint on `memo_id` and active grant; idempotency key; audit event for every
transition; accepted terms immutable.

**Residual:** a compromised seller key can sign a fake acceptance. Revocation
and audit limit the damage.

### T-07 Revocation lag

A revoked grant or key continues to work until the seller refreshes.

**Mitigations:** short grant TTL; signed revocation list with short TTL; push
notification; emergency denylist; high-value grants use introspection.

**Residual:** the seller's refresh interval is the worst-case window. Document
it and let the seller choose a stricter mode.

### T-08 Delisting abuse

The root operator delists an organization for commercial or political reasons.

**Mitigations:** published reason category; appeal panel; audit; separation of
the neutral registry from any commercial marketplace; transparency log.

**Residual:** the initial operator has unilateral power. Governance reform is
the long-term answer, not a protocol feature.

### T-09 Metadata privacy

The root sees who requested access to whom, when, for what purpose, and at what
price.

**Mitigations:** minimize fields; pseudonymous `user_ref`; no payloads; retention
limits; role-based access; aggregate rather than expose the connection graph;
purpose limitation.

**Residual:** the connection graph is commercially sensitive even when it is not
personal data. A root insider can still infer business relationships.

### T-10 Denial of service

A flood of searches or memo requests exhausts the control plane.

**Mitigations:** rate limits by org, agent, and IP; query complexity limits;
pagination caps; edge caching; queueing; load shedding; separate read and grant
paths.

**Residual:** a determined attacker can still degrade new connections. Cached
reads and existing grants continue.

### T-11 Malicious manifest content

Oversized JSON, deeply nested schemas, external `$ref`, or a URL that triggers
SSRF.

**Mitigations:** size and depth limits; no automatic network `$ref`; endpoint
URL allowlist or scheme check; no fetching private addresses; schema
validation; HTML/script sanitization where manifests are rendered.

**Residual:** a client that renders manifests unsafely can be attacked.

### T-12 Key compromise

An organization or root key is stolen.

**Mitigations:** HSM/KMS; threshold signing for the root; rotation; revocation;
short-lived delegated keys; transparency log; incident process.

**Residual:** root key compromise is the catastrophic case. Threshold signing
and independent operators are the mitigation; neither is in the initial
deployment.

### T-13 Cross-tenant access in a private deployment

A user in one tenant queries another tenant's agents or audit events.

**Mitigations:** tenant-scoped queries enforced in the data layer; row-level
security; separate keys; tests that attempt cross-tenant reads; no shared
cache keys across tenants.

**Residual:** a misconfigured private deployment can still leak. The tenant owns
the configuration.

### T-14 Supply chain

A malicious dependency in the MCP server, SDK, or registry.

**Mitigations:** pinned dependencies, lockfiles, provenance, signed releases,
SBOM, dependency scanning, minimal dependency surface.

**Residual:** open-source consumers must verify releases and pin versions.

## 6. Security requirements

The normative requirements are in `../spec/security.md`. The short version:

- sign manifests and grants; verify before use;
- bind grants to audience, agent, and proof-of-possession;
- never pass a buyer's token through to an upstream service;
- keep grants out of caches and logs;
- publish and consume revocation;
- validate all inputs and bound all sizes;
- keep payloads out of the control plane;
- make delisting and key changes auditable.

## 7. Residual risk statement

afDNS proves **authorization**, not **behavior**. It can show that a seller
accepted a memo and that a buyer received a grant for a scope. It cannot prove
that the seller stayed within scope, that the model behaved safely, or that the
payload was handled correctly. Those guarantees require the seller's own
controls, a local gateway, or a separate audit regime.

The root operator is a trust anchor. A compromised root can forge delegations
and grants. Threshold signing and independent governance reduce that risk; they
do not eliminate it.
