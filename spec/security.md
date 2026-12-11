# Security Requirements

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Related | `../docs/threat-model.md`, `grant.md`, `revocation.md` |

## 1. Transport

- All control-plane and data-plane traffic MUST use TLS 1.2 or later; TLS 1.3
  is RECOMMENDED.
- Local HTTP deployments MUST bind to loopback and validate `Origin`; a public
  deployment MUST NOT expose an unauthenticated endpoint.
- Servers MUST reject a request whose `Origin` is present and not allowed.
- Clients MUST verify the server certificate and hostname.

## 2. Signatures and keys

- Manifests MUST be signed by the organization key delegated by the root.
- Grants and revocation lists MUST be signed by the root.
- Algorithms: `EdDSA` (Ed25519) RECOMMENDED; `ES256` allowed. `none` and HMAC
  with a shared public secret are forbidden.
- Verifiers MUST resolve `kid` through a pinned JWKS and MUST reject an unknown
  or revoked key.
- Private keys MUST live in an HSM or managed KMS for the root; organization
  keys SHOULD use an HSM or a hardware-backed keystore.
- Root keys SHOULD use threshold signing. The initial deployment MAY use a
  single custodian with documented controls.
- Key rotation MUST overlap for a bounded period; a compromised key MUST be
  revoked immediately.

## 3. Grants

- A grant MUST have `aud` equal to one seller organization and `agent_id` equal
  to one agent.
- A grant MUST have a `cnf` proof-of-possession binding (DPoP or mTLS).
- A grant MUST be short-lived: default 3600 seconds, maximum 86400 seconds with
  explicit seller approval.
- A grant MUST NOT be cached, logged, or stored in a shared cache.
- A seller MUST verify signature, issuer, audience, agent, expiry, replay,
  proof-of-possession, and revocation before use.
- A seller MUST NOT pass the buyer's grant to an upstream API. Use a separate,
  scoped upstream credential.
- A grant MUST NOT contain raw user IDs, names, emails, or phone numbers.

## 4. Token passthrough and confused deputy

- The root MUST NOT accept a token issued for another service.
- The root MUST NOT forward a client token to another service.
- A seller MUST authorize against the grant's `sub`, `aud`, `agent_id`, and
  `scope`, not a global service identity.
- A seller acting for a buyer MUST NOT exceed the buyer's scope or budget.
- A proxy MUST NOT reuse a static client ID across tenants.

## 5. Input validation

- Validate every field against the schema; reject unknown required semantics,
  not unknown optional fields.
- Bound string lengths, array sizes, JSON depth, and total request size.
- Do not dereference a network `$ref` automatically. If enabled, use an
  allowlist, timeouts, size limits, and block loopback/link-local/private
  addresses.
- Validate endpoint URLs: HTTPS only (except explicit local dev), no
  credentials in the URL, no fragment, bounded length.
- Reject control characters and header injection in names and IDs.
- Escape or sanitize manifest text before rendering it in a UI.

## 6. Replay and freshness

- Grants include `jti`; sellers keep a replay cache for at least the grant TTL.
- Memos and grants include `iat` and `exp`; verifiers allow at most 60 seconds
  of clock skew.
- Manifests include `expires_at`; a resolver MUST NOT return an expired manifest
  as fresh.
- Revocation lists include `version` and `expires_at`; a client MUST reject an
  older version and treat an expired list as stale.

## 7. Privacy

- The root MUST NOT store payloads, attachments, model context, or raw user IDs
  in the shared deployment.
- `user_ref` MUST be pseudonymous and non-reversible without the organization's
  mapping.
- Audit access MUST be role-based and logged.
- Retention MUST follow the governance policy; “keep everything forever” is not
  a policy.
- A tenant deployment that stores raw user IDs MUST document its DPDP role and
  access controls.

## 8. Availability and abuse

- Rate limit by organization, agent, IP, and operation.
- Separate read and grant paths; a search flood MUST NOT exhaust grant signing.
- Cap query complexity, page size, and result size.
- Fail closed for high-risk operations when revocation state is stale.
- Cache reads, never grants.
- Log structured events without secrets.

## 9. Delisting and audit

- Delisting MUST remove delegation and index entries, revoke grants, and
  preserve audit.
- Every memo, grant, revocation, and delisting event MUST be append-only and
  tamper-evident.
- The root SHOULD publish a signed transparency log of delegations, key
  changes, and delistings.

## 10. Supply chain

- Pin dependencies and commit lockfiles.
- Publish signed releases and an SBOM.
- Scan dependencies for known vulnerabilities.
- Keep the MCP server's default configuration secure: auth required, no
  permissive CORS, no development secrets, no debug endpoints in production.

## 11. Non-claims

afDNS does not secure the seller's payload, model, or runtime. It does not
guarantee that a seller honors a grant. It proves authorization, not behavior.
Those guarantees require the seller's controls, a local gateway, or a separate
audit regime.
