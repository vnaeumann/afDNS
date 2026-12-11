# Grant — Entitlement and Session Credential

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Schema | [`schemas/grant.schema.json`](schemas/grant.schema.json) |

## 1. Two objects

| Object | Purpose | Bearer? | Lifetime |
|---|---|---|---|
| **Entitlement** | Optional pre-approved policy for a repeat pair | No | Up to 24 hours |
| **Session grant** | Credential for one connection or short session | Yes, but proof-of-possession bound | Default 1 hour; max 24 hours with approval |

An entitlement is a policy record. It lets the root auto-approve a matching
memo. It cannot be presented to a seller as access.

A session grant is the credential the buyer presents to the seller. It is
issued only after an accepted memo or an explicit auto-approval.

### Entitlement lifecycle

An entitlement is created by the seller, not the buyer. The seller reviews a
first memo, accepts it, then records a rule for that pair: allowed scopes,
maximum TTL, call cap, optional data-class restrictions and rate limits. The
rule carries a `policy_version`.

On each later request the root checks the buyer, agent, scopes, TTL, caps, and
data classes against the rule. A match records `approval: policy` with the
policy version, creates the memo anyway, and issues a grant after the normal
checks. Auto-approval cannot bypass delisting, key or agent revocation, a cap,
a data-class restriction, or a human-approval requirement.

Withdrawing an entitlement stops future auto-approvals. It does not invalidate
live grants; revoke those separately if access must end now.

The current draft caps an entitlement at 24 hours. That is in tension with the
purpose of repeat-pair approval, since it forces daily renewal. Either the cap
belongs to a review cycle rather than the record lifetime, or entitlements need
longer lifetimes with periodic re-attestation. This is an open decision (OQ-10
in [`../docs/prd.md`](../docs/prd.md) §9).

## 2. Session grant

### JWT header

```json
{
  "alg": "EdDSA",
  "kid": "afdns_grant_key_2026_11",
  "typ": "afdns-grant+jwt"
}
```

### Claims

```json
{
  "iss": "https://afdns.example",
  "sub": "org_01JBANKA",
  "aud": "org_01JBANKB",
  "agent_id": "agt_01JDISPUTE",
  "scope": ["dispute:read", "dispute:respond"],
  "memo_id": "memo_01J...",
  "grant_id": "grt_01J...",
  "jti": "01J...",
  "iat": 1780000000,
  "exp": 1780003600,
  "cnf": {"jkt": "sha256-thumbprint-of-dpop-key"},
  "budget": {"unit": "calls", "max": 100},
  "price_version": "uap:12:per_call",
  "policy_version": 42
}
```

| Claim | Required | Meaning |
|---|---|---|
| `iss` | Yes | Root registry identifier |
| `sub` | Yes | Buyer organization |
| `aud` | Yes | Seller organization; one seller only |
| `agent_id` | Yes | Seller agent |
| `scope` | Yes | Approved scopes |
| `memo_id` | Yes | Accepted memo |
| `grant_id` | Yes | Grant identifier |
| `jti` | Yes | Unique token ID for replay detection |
| `iat` | Yes | Issued at |
| `exp` | Yes | Expiry |
| `cnf` | Yes | Proof-of-possession binding |
| `budget` | No | Call or unit cap |
| `price_version` | No | UAP metadata version |
| `policy_version` | No | Auto-approval or policy version |

The grant MUST NOT contain a raw user ID. If a user reference is needed, use
`user_ref`, not a name, email, or phone number.

## 3. Lifetime rules

- Default `exp - iat` is 3600 seconds.
- Maximum is 86400 seconds, and only with explicit seller approval in the memo.
- `exp - iat` MUST NOT exceed `approved_ttl_seconds`.
- A grant MUST NOT be renewed silently. Renewal creates a new grant with a new
  `jti`, bound to the same or a new memo.
- For long-running work, prefer a task handle or a renewal loop over a 24-hour
  bearer token.

## 4. Proof of possession

The `cnf` claim binds the grant to a key:

- DPoP: `{"jkt": "<JWK SHA-256 thumbprint>"}`. The buyer presents a DPoP proof
  with the request; the seller verifies the proof and the thumbprint.
- mTLS: `{"x5t#S256": "<certificate SHA-256 thumbprint>"}`. The buyer presents
  the certificate; the seller verifies the thumbprint.

A grant without `cnf` is a bearer token and MUST be rejected by a conforming
seller. The only exception is a deployment that explicitly configures a
short-lived bearer mode for a legacy adapter; that mode MUST be labeled
insecure.

## 5. Issuance

### MCP tool: `issue_grant`

```json
{
  "memo_id": "memo_01J...",
  "cnf": {"jkt": "..."},
  "requested_ttl_seconds": 3600,
  "idempotency_key": "01J..."
}
```

Returns `{grant_id, grant, claims, expires_at}`. The grant is never cached.

### HTTP

```
POST /v1/grants
Authorization: Bearer <buyer token>
Idempotency-Key: ...
{
  "memo_id": "memo_01J...",
  "cnf": {"jkt": "..."},
  "requested_ttl_seconds": 3600
}
```

The root checks:

1. the memo is `accepted` and the caller is the buyer;
2. the requested scope and TTL are within the accepted terms;
3. the seller agent is active and not revoked;
4. the buyer and seller are admitted and not delisted;
5. the memo has not expired;
6. the policy allows issuance;
7. the `cnf` key is valid.

It returns the signed JWT and a `grant_id`. The grant is not cached.

## 6. Verification

A seller MUST:

1. fetch the root JWKS and cache it with a short TTL;
2. verify the JWS signature and `kid`;
3. verify `iss` is the trusted root;
4. verify `aud` equals its own `org_id`;
5. verify `agent_id` is the intended agent;
6. verify `exp` with a bounded clock skew;
7. verify `jti` has not been used before;
8. verify the DPoP proof or mTLS thumbprint matches `cnf`;
9. check the revocation list for the `grant_id`, `jti`, key, agent, and org;
10. enforce `scope` and `budget` in its own authorization layer.

Local verification is the default. Introspection is optional for high-value
grants:

```
POST /v1/grants/introspect
Authorization: Bearer <seller token>
{"grant": "<jwt>"}
```

The response returns `active`, `expired`, or `revoked`, plus the claims.

## 7. Seller enforcement

The seller is the enforcement point. It MUST:

- authorize against `sub`, `aud`, `agent_id`, and `scope`, not a global service
  identity;
- reject a grant for another seller or agent;
- reject an expired or replayed grant;
- stop work when the revocation list says revoked;
- never pass the buyer's grant to an upstream API;
- use its own upstream credential, scoped to the work.

The root cannot inspect whether the seller honored the scope. That is a
residual risk, documented in the threat model.

## 8. Revocation

- The buyer, seller, or root may revoke a grant.
- Revocation adds an entry to the signed revocation list.
- The seller's refresh interval is the worst-case window.
- A revoked grant remains in audit forever; it is not deleted.

## 9. Token exchange

A seller that needs its own local token MAY exchange the afDNS grant at its own
authorization server using OAuth 2.0 Token Exchange (RFC 8693). The exchange:

- MUST validate the afDNS grant first;
- MUST issue a token with scope ≤ the grant scope;
- MUST NOT pass the afDNS grant through to a downstream API;
- MUST record the `grant_id` and `memo_id` in its audit.

This keeps the seller's internal authorization model while preserving the
afDNS consent chain.

## 10. Errors

| Condition | Code |
|---|---|
| Memo not accepted | `memo_not_accepted` |
| TTL exceeds approval | `ttl_exceeds_approval` |
| Scope exceeds approval | `scope_exceeds_approval` |
| Seller agent revoked | `revoked` |
| Buyer or seller delisted | `forbidden` |
| Wrong audience at the seller | `grant_audience_mismatch` |
| Expired | `grant_expired` |
| Replayed `jti` | `grant_replayed` |
| Missing or invalid `cnf` | `grant_proof_invalid` |
| Grant revoked | `grant_revoked` |
