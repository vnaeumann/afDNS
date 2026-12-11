# 006 — How DNS-Like afDNS Is, and Where It Is Not

## Decision

Borrow DNS's read path — delegation, signed records, content addressing, TTLs,
negative answers, and edge caching. Do not model per-connection authorization
on DNS. afDNS is a trust registry with a consent ledger and a credential
issuer, not a DNS root that also decides who may connect.

## Context

DNS is the obvious analogy: a root, delegated names, authoritative servers,
caches, and TTLs. It explains discovery well and misleads on authorization. The
name "afDNS" invites the second reading, so the boundary needs to be explicit.

## What transfers

| DNS mechanism | afDNS equivalent |
|---|---|
| Root delegates a zone | afDNS delegates a namespace or index entry to an organization |
| Multiple root server identities | Regional afDNS replicas and operators |
| Anycast | Nearest edge serves reads |
| Signed zone data | Signed manifests, grants, and revocation lists |
| Resolver cache and TTL | Edge cache, `ttlMs`, `Cache-Control`, ETag |
| Zone transfer | Replicated, append-only index log |
| Negative caching | Cached not-found and revoked results with short TTLs |
| Record types | Manifest, pointer, memo, grant, revocation list, audit event |

## What does not transfer

- **Per-query authorization.** DNS answers are read-mostly and unauthenticated
  by default. A grant is a write on every new connection. A central database
  write per grant would make afDNS the bottleneck it exists to avoid.
- **Root silence.** A DNS root does not learn who queried a domain. afDNS learns
  who requested a connection to whom, for what, and what was decided. That
  connection graph is commercially sensitive even with opaque identifiers.
- **Consent.** DNS has no negotiated terms, no counter-offer, and no record of
  approval. A memo is a contract-shaped object, not a query.
- **Delisting.** A DNS root can remove a TLD, but it is rare, slow, and
  governed. An afDNS root that removes organizations is exercising a
  regulatory-style power and needs published reasons and an appeal.
- **Fees.** DNS root operators are not per-query toll booths. A registry fee is
  a membership or service fee, not a transaction tax.

## What it is closer to

| System | Borrowed property |
|---|---|
| DNS | Delegation, signed records, caching, TTL, negative answers |
| X.509 and certificate transparency | Organization keys, signed identity claims, append-only public log |
| OCSP and CRLs | Signed revocation status with a bounded staleness window |
| OAuth token services | Short-lived, audience-bound credentials with proof of possession |
| A consent ledger | Durable record of who asked, who approved, under which policy |

The accurate one-liner: **DNS-shaped discovery, certificate-style delegation,
OCSP-style revocation, OAuth-style grants, with a consent ledger on top.**

## Why this choice

- The failure that matters is not "the root is down." It is "the root is the
  only place that can authorize, so everything stops." Delegation and caching
  keep reads available without the root.
- Short-lived grants verified locally keep the root off the per-connection hot
  path. A seller can verify with a cached JWKS and a cached revocation list.
- Signed data lets any replica serve and lets the client verify without trusting
  the replica.
- A consent record is the part DNS never had. It is why the system exists.

## Trade-offs

- Delegated edge signers need short-lived keys and a revocation path. A stolen
  edge key can issue grants until it expires.
- Cached manifests can be stale. Short pointer TTLs and digest checks bound it.
- A root outage still blocks new pairs, even while cached reads continue.
- Revocation propagation is bounded by the seller's refresh interval, not by the
  moment of revocation.
- The DNS analogy invites "just make it like DNS" pressure that ignores the
  grant write path and the consent record.

## Operational consequences

- **Endpoint change is a pointer move, not an edit.** A new manifest with the
  same `agent_id` produces a new digest; the pointer moves atomically and the
  old digest remains fetchable until expiry or revocation. Live sessions are
  unaffected.
- **Measure the read and write paths separately.** Search and resolve are
  cacheable reads. Grant issuance is a write with a signing cost. Revocation is
  a propagation problem. A single "latency" number hides which one is slow.
- **Do not claim DNS-scale properties.** DNS handles a different query mix, has
  no per-connection write, and does not keep a consent record. No afDNS scale
  claim is made in this draft.

## When to revisit

If most connections are pre-authorized and grants become read-mostly, afDNS can
look more like DNS. If every connection needs a fresh central decision, it looks
more like an authorization service and must be scaled and governed as one. The
current design bets on pre-authorization and short-lived grants.
