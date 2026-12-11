# Two-organization example

Bank A buys, Bank B sells. The example exercises discovery, consent, a grant,
and revocation without any payment, model, or external service.

| Organization | Role | Agent | Capability | Protocol | UAP |
|---|---|---|---|---|---|
| Bank A (`org_01JBANKA`) | buyer and seller | Account Summary Agent (`agt_01JACCOUNT`) | `account.summary` | HTTP | not priced |
| Bank B (`org_01JBANKB`) | seller | Dispute Resolution Agent (`agt_01JDISPUTE`) | `dispute.resolve` | A2A + MCP | 12 per call |
| Bank B (`org_01JBANKB`) | seller | KYC Verification Agent (`agt_01JKYC`) | `kyc.verify` | MCP | 5 per call |

All three manifests are `public`. The IDs above are illustrative; `afdns seed`
generates ULIDs at runtime and publishes the same three agents. The seed builds
its own manifest bodies; these files show the full field shape, including
optional metadata.

## Files

| File | Schema | Notes |
|---|---|---|
| `bank-b-dispute.json` | `manifest.schema.json` | Bank B dispute agent, A2A and MCP |
| `bank-b-kyc.json` | `manifest.schema.json` | Bank B KYC agent, MCP |
| `bank-a-account-summary.json` | `manifest.schema.json` | Bank A account summary, HTTP |
| `memo-request.json` | `MemoRequest` in `../../spec/openapi.yaml` | Bank A asks Bank B for a dispute connection |
| `grant-request.json` | `GrantRequest` in `../../spec/openapi.yaml` | Buyer requests a grant for an accepted memo |

The schema files are in `../../spec/schemas/`. The three manifests are the
inner `manifest` objects, not signed envelopes. A `schema_version` of `0.1.0`
and a future `expires_at` are required.

## How signing works

The registry computes `sha256:` over the RFC 8785 canonical bytes of the
manifest object. It then signs those bytes as a compact JWS with the
organization's active Ed25519 key and stores the envelope:

```json
{
  "manifest": { "...": "the object in these files ..." },
  "signature": { "alg": "EdDSA", "kid": "org_bankb_key_1", "jws": "..." }
}
```

In this dev implementation the SQLite database holds the org private keys, so
`afdns publish` and `afdns seed` sign server-side (`publish_manifest(...,
sign=True)`). In production the organization signs with its own key and the
root only verifies. The digest covers the manifest only; the signature is not
part of it.

`afdns seed` creates both orgs, their keys, all three manifests, and one bearer
token per org. The checked-in IDs are examples. To publish one of these files
against a seeded database, first replace `org_id` and `agent_id` with the values
printed by `afdns seed`, then:

```bash
afdns publish --db afdns.db --org <org_id> --manifest examples/two-orgs/bank-b-dispute.json
```

`--org` names the owning organization; the manifest's `org_id` must match it.

## Walkthrough

From `impl/` with the virtual environment active:

```bash
afdns init --db afdns.db
afdns seed --db afdns.db
```

The seed output lists both org IDs and their bearer tokens. Keep them; HTTP
calls and the HTTP MCP endpoint use one. Then run the whole control-plane flow
locally:

```bash
afdns demo --db afdns.db
```

`demo` publishes, searches, resolves, creates a memo as Bank A, accepts it as
Bank B, issues and introspects a grant, then revokes it. The same flow over HTTP
is in the package [README](../README.md) and in `scripts/demo.sh`.

To drive it by hand, start the server and use the tokens:

```bash
afdns serve --db afdns.db --host 127.0.0.1 --port 8080
```

1. **Search**: `GET /v1/agents?capability=dispute.resolve` with the Bank A
   token. The result has `agent_ref`, `digest`, `price`, and `ttl_ms`.
2. **Resolve**: `GET /v1/agents/{org_id}/{agent_id}` returns the signed
   envelope, the digest, and `revocation_status: "active"`.
3. **Request**: `POST /v1/memos` with the fields in `memo-request.json`. The
   memo starts in `sent`; the buyer is the token's org.
4. **Accept**: Bank B calls `POST /v1/memos/{memo_id}/respond` with
   `{"action": "accept", "approved_ttl_seconds": 3600}`. The state becomes
   `accepted`. The dev registry signs the acceptance with Bank B's stored key.
5. **Grant**: Bank A calls `POST /v1/grants` with the memo ID and a `cnf.jkt`
   thumbprint. The grant binds buyer, seller, agent, scope, memo, and expiry;
   `budget` carries the call cap when set.
6. **Verify**: Bank B calls `POST /v1/grants/introspect` and sees `active`.
7. **Revoke**: Bank A calls
   `POST /v1/grants/{grant_id}/revoke` with `buyer_revoked`. The next
   introspection returns `revoked`.

A counter or deny is also legal before issuance. A counter must narrow scope,
TTL, or calls; it cannot expand them. Accepted terms are immutable.

## What the example does not do

- No message, task, or payload crosses the registry. `purpose` is bounded text;
  evidence and documents stay between the organizations.
- `memo-request.json` uses illustrative `seller_org_id` and `seller_agent_id`
  values; replace them with the IDs returned by search or printed by
  `afdns seed`.
- `grant-request.json` uses a placeholder `memo_id` and `cnf.jkt`. Replace both:
  the memo must be `accepted`, and the thumbprint must belong to the buyer's
  DPoP key. A real connection also presents a DPoP proof to the seller.
- UAP is a placeholder unit. There is no payment, settlement, or refund.
