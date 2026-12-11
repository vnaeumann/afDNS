# 004 — Grants, Not API Keys

## Decision

The runtime credential is a short-lived, audience-bound grant with
proof-of-possession. API keys remain a seller-internal or legacy mechanism, not
the afDNS contract.

## Context

Agent services are often sold with an API key. It is simple and familiar. It is
also a long-lived bearer secret that is hard to scope, hard to revoke, and easy
to leak.

## Options

| Option | Scope | Lifetime | Revocation | Delegation |
|---|---|---|---|---|
| **API key** | Coarse | Long | Rotate and redeploy | None |
| **OAuth client credentials** | Scoped | Short/refresh | Central | Limited |
| **Signed grant** | Per seller/agent/scope | Minutes to hours | Revocation list | Yes, with attenuation |
| **mTLS certificate** | Strong identity | Long | CRL/OCSP | Limited |

## Why this choice

- A grant is bound to one seller and one agent. A stolen grant cannot be used
  against another seller.
- A short expiry limits the damage. A one-hour default is long enough for a
  session and short enough to bound abuse.
- `cnf` with DPoP or mTLS makes the grant proof-of-possession, not a bearer
  secret.
- The seller verifies locally against JWKS and a revocation list. It does not
  need a central introspection call on every request.
- The memo gives the grant a purpose and a consent record.

## Trade-offs

- Sellers must implement JWT verification, clock-skew handling, replay
  protection, and revocation refresh. That is real work. A verifier sidecar in
  the SDK reduces it.
- Short-lived grants create a renewal path. The client must handle expiry.
- Revocation is eventually consistent. The seller's refresh interval is the
  worst-case window.
- A seller that only supports API keys needs an adapter or a token exchange.

## When to revisit

If sellers cannot adopt local verification, offer a hosted verifier or
introspection service. If a deployment is entirely legacy, allow an API-key
adapter at the seller boundary, but keep the afDNS grant as the authorization
record.
