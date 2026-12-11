# afDNS reference implementation

Runnable reference implementation of the afDNS 0.1.0-draft control plane:
signed manifests, discovery, memo/consent, session grants, revocation, audit,
and an MCP server. It is a development registry: single node, SQLite, local
keys. The normative contract is [../spec/](../spec/); the module boundaries
are fixed in [CONTRACT.md](CONTRACT.md).

It authorizes a connection and stays out of the data plane. It does not carry
messages, inspect payloads, run agents, host models, hold funds, or rank
sellers. UAP is a placeholder unit of account.

## Install

Python 3.11 or newer, plus [uv](https://docs.astral.sh/uv/).

```bash
cd impl
uv venv
uv pip install -e '.[dev]'
source .venv/bin/activate
```

The `afdns` entry point comes from `[project.scripts]` in `pyproject.toml`.

## Quickstart

```bash
afdns init --db afdns.db
afdns seed --db afdns.db
```

`seed` creates `Bank A` and `Bank B`, their signing keys, one bearer token per
organization, and three public agents:

| Org | Agent | Capability | Protocol | UAP |
|---|---|---|---|---|
| Bank B | Dispute Resolution Agent | `dispute.resolve` | A2A + MCP | 12 per call |
| Bank B | KYC Verification Agent | `kyc.verify` | MCP | 5 per call |
| Bank A | Account Summary Agent | `account.summary` | HTTP | not priced |

Copy the two org IDs and tokens from the seed output. The tokens are bearer
credentials; do not commit them.

Start the HTTP and MCP server:

```bash
afdns serve --db afdns.db --host 127.0.0.1 --port 8080
```

The issuer in grant claims defaults to `https://afdns.local`; set
`AFDNS_ISSUER` to the root identifier you want in `iss`.

In another terminal, with the same virtual environment and database, run the
whole control-plane flow locally:

```bash
afdns demo --db afdns.db
```

`demo` publishes, searches, resolves, creates a memo as Bank A, accepts it as
Bank B, issues and introspects a grant, then revokes it. For the same flow over
HTTP with curl and a throwaway database, run `scripts/demo.sh`.

Stdio MCP for one organization:

```bash
afdns mcp --db afdns.db --org <org_id>
```

The rest of this README covers the HTTP API, MCP client configuration, module
map, and security boundary.

## HTTP walkthrough

Every `/v1` route takes a bearer token. The JWKS document, `/healthz`, and
`/readyz` are public; `/__stats` is a dev-only counter endpoint. The token
identifies the calling organization. `/healthz` is process liveness;
`/readyz` performs a real database read. Responses with an `ETag` return `304`
when the request carries a matching `If-None-Match`. Search results and
non-public manifests use `Cache-Control: private` plus `Vary: Authorization`.
Run these in one shell so the variables carry over.

```bash
export BASE=http://127.0.0.1:8080
export BANK_A_TOKEN='<Bank A token from afdns seed>'
export BANK_B_TOKEN='<Bank B token from afdns seed>'
```

`jq` is used for readability; `python3 -m json.tool` works as a fallback
pretty-printer.

### Search

```bash
SEARCH=$(curl -s "$BASE/v1/agents?capability=dispute.resolve&limit=20" \
  -H "Authorization: Bearer $BANK_A_TOKEN")
echo "$SEARCH" | jq .

SELLER_ORG=$(echo "$SEARCH" | jq -r '.items[0].org_id')
SELLER_AGENT=$(echo "$SEARCH" | jq -r '.items[0].agent_id')
```

Filters are `query`, `capability`, `protocol`, `service_type`, `org_id`,
`max_price_uap`, `cursor`, and `limit`. Results are deterministic for an index
version and carry a manifest `digest`, `ttl_ms`, and `agent_ref`.

### Resolve

```bash
curl -s "$BASE/v1/agents/$SELLER_ORG/$SELLER_AGENT" \
  -H "Authorization: Bearer $BANK_A_TOKEN" \
  | jq '{digest, revocation_status,
         display_name: .manifest.manifest.display_name,
         protocols: .manifest.manifest.protocols}'
```

The response is the signed envelope plus the digest, `pointer_ttl_ms`, and
`revocation_status`. The immutable envelope is also available at
`GET /v1/manifests/{digest}`.

### Request a memo

```bash
MEMO=$(curl -s -X POST "$BASE/v1/memos" \
  -H "Authorization: Bearer $BANK_A_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: readme-memo-1" \
  -d "$(jq -n --arg org "$SELLER_ORG" --arg agent "$SELLER_AGENT" '{
    seller_org_id: $org,
    seller_agent_id: $agent,
    purpose: "resolve a disputed card transaction",
    scopes: ["dispute.resolve"],
    data_classes: ["transaction_id", "customer_reference"],
    requested_ttl_seconds: 3600,
    max_calls: 100,
    price_ack: {unit: "UAP", amount: 12, mode: "per_call"},
    approval: "human"
  }')")

echo "$MEMO" | jq '{memo_id, state, seller, expires_at}'
MEMO_ID=$(echo "$MEMO" | jq -r '.memo_id')
```

The memo records terms, not task data. It starts in `sent`; only the named
seller can accept, deny, or counter it.

### Accept as the seller

```bash
curl -s -X POST "$BASE/v1/memos/$MEMO_ID/respond" \
  -H "Authorization: Bearer $BANK_B_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action":"accept","approved_ttl_seconds":3600}' \
  | jq '{memo_id, state, approved_ttl_seconds,
         signed: (.seller_signature != null)}'
```

The dev registry signs the acceptance with Bank B's stored organization key.
The `seller_signature` field in `../spec/openapi.yaml` is for deployments where
the caller signs; this implementation fills it server-side. A counter must
narrow scope, TTL, or calls.

### Issue a grant

```bash
JKT=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')

GRANT_RESPONSE=$(curl -s -X POST "$BASE/v1/grants" \
  -H "Authorization: Bearer $BANK_A_TOKEN" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: readme-grant-1" \
  -d "$(jq -n --arg memo "$MEMO_ID" --arg jkt "$JKT" '{
    memo_id: $memo,
    requested_ttl_seconds: 3600,
    cnf: {jkt: $jkt}
  }')")

echo "$GRANT_RESPONSE" | jq '{grant_id: .claims.grant_id,
                              scope: .claims.scope,
                              aud: .claims.aud,
                              exp: .claims.exp}'
GRANT=$(echo "$GRANT_RESPONSE" | jq -r '.grant')
GRANT_ID=$(echo "$GRANT_RESPONSE" | jq -r '.claims.grant_id')
```

The `jkt` above is a placeholder thumbprint. A real buyer holds the matching
DPoP private key and presents a proof to the seller. The grant binds buyer,
seller, agent, scope, memo, and expiry; when present, `budget` carries the call
cap. Grants are never cached.

### Verify

Sellers verify locally by default. Introspection is optional and is what the
HTTP API exposes:

```bash
curl -s -X POST "$BASE/v1/grants/introspect" \
  -H "Authorization: Bearer $BANK_B_TOKEN" \
  -H "Content-Type: application/json" \
  -d "$(jq -n --arg grant "$GRANT" '{grant: $grant}')" \
  | jq '{status, revocation_version,
         claims: {sub: .claims.sub, aud: .claims.aud,
                  agent_id: .claims.agent_id, scope: .claims.scope}}'
```

A seller must also check the revocation list, the DPoP or mTLS proof, replay of
`jti`, and its own scope and budget limits.

### Revoke

```bash
curl -s -X POST "$BASE/v1/grants/$GRANT_ID/revoke" \
  -H "Authorization: Bearer $BANK_A_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"reason_code":"buyer_revoked"}' \
  | jq .
```

Repeat the introspection with the Bank B token; the status becomes `revoked`.
The signed list is available at `GET /v1/revocations` and includes a monotonic
`version`:

```bash
curl -s "$BASE/v1/revocations" -H "Authorization: Bearer $BANK_B_TOKEN" \
  | jq '{version, entries: [.entries[] | {type, subject, reason_code}]}'
```

Root public keys for offline manifest and grant verification:

```bash
curl -s "$BASE/.well-known/afdns/jwks.json" | jq .
```

Errors use RFC 9457 `application/problem+json` with a stable `code`, a
`request_id`, and a `retryable` flag.

## MCP

`afdns serve` mounts a stateless Streamable HTTP MCP endpoint at `/mcp`.
`afdns mcp` runs the same server over stdio.

Streamable HTTP client configuration:

```json
{
  "mcpServers": {
    "afdns": {
      "type": "streamable-http",
      "url": "http://127.0.0.1:8080/mcp",
      "headers": {
        "Authorization": "Bearer <token printed by afdns seed>"
      }
    }
  }
}
```

Some clients call the transport type `http`; the URL and the bearer header are
what matter. The endpoint is stateless: no `Mcp-Session-Id` is required, and
state is referenced by explicit memo or grant IDs, not by the transport
session. `POST /mcp` is the direct endpoint; an older `/mcp/` path returns a
307. A client that pins the modern protocol version (`2026-07-28`) saves one
`server/discover` round trip; auto-negotiation is the portable default.

Stdio configuration, acting as one organization by default:

```json
{
  "mcpServers": {
    "afdns": {
      "command": "/absolute/path/to/impl/.venv/bin/afdns",
      "args": [
        "mcp",
        "--db", "/absolute/path/to/impl/afdns.db",
        "--org", "org_01JBANKB"
      ]
    }
  }
}
```

With `--org` and no `Authorization` header, the stdio server uses that
organization as the actor. Replace the example `org_01JBANKB` with the org ID
printed by `afdns seed`. That default is a development convenience, not an
authentication mechanism.

Tools: `search_agents`, `resolve_agent`, `request_connection`, `get_memo`,
`list_memos`, `respond_to_memo`, `cancel_memo`, `issue_grant`, `verify_grant`,
`revoke_grant`, `report_connection`. The server is a control plane; it never
proxies a seller's tools or payloads.

## CLI

| Command | Purpose |
|---|---|
| `afdns init --db afdns.db` | Create the SQLite schema |
| `afdns seed --db afdns.db` | Create two orgs, three agents, keys, manifests, tokens |
| `afdns serve --db afdns.db --host 127.0.0.1 --port 8080` | HTTP API and MCP endpoint |
| `afdns mcp --db afdns.db --org <org_id>` | Stdio MCP server for one org |
| `afdns demo --db afdns.db` | Run the full memo/grant/revoke flow in-process |
| `afdns publish --db afdns.db --org <org_id> --manifest <file>` | Sign and publish a manifest object |
| `afdns search --db afdns.db --query <text>` | Local index search, no HTTP |
| `afdns resolve --db afdns.db --agent-ref <urn>` | Local resolve |

`init`, `seed`, `demo`, `publish`, `search`, and `resolve` accept `--json`.

Example manifests and request bodies are in [`examples/two-orgs/`](examples/two-orgs/)
with a walkthrough in [`examples/README.md`](examples/README.md).

## Architecture

```
CLI ──► cli.py ─────────────────────┐
HTTP ─► http_api.py ────────────────┼──► registry.py ──► store.py (SQLite)
MCP ──► mcp_server.py ──► tools.py ─┘         │
                                              ├──► memo.py
                                              ├──► grant.py
                                              ├──► revocation.py
                                              └──► audit.py
```

| Module | Responsibility |
|---|---|
| `errors.py` | Error hierarchy and RFC 9457 problem mapping |
| `ids.py` | ULIDs and `urn:afdns:agent:` references |
| `timeutil.py` | UTC clock and RFC 3339 formatting |
| `canonical.py` | RFC 8785 canonical bytes and `sha256:` digests |
| `crypto.py` | Ed25519 keys, JWKS, JWS, thumbprints, DPoP verification |
| `models.py` | JSON shapes for manifest, memo, grant, revocation, audit |
| `validation.py` | JSON Schema validation against packaged schemas |
| `store.py` | SQLite schema, WAL, busy timeout, serialized writes |
| `registry.py` | The single service the adapters call; orchestrates all state |
| `memo.py` | Memo state machine, counters, expiry, approval |
| `grant.py` | Grant issuance, claims, verification, replay, introspection |
| `revocation.py` | Signed revocation list, monotonic versions, 30 s TTL |
| `audit.py` | Append-only authorization events; no payloads |
| `tools.py` | Tool surface and actor resolution from headers or default org |
| `mcp_server.py` | MCP tools, Streamable HTTP, stdio |
| `http_api.py` | FastAPI routes, bearer auth, problem responses, `/__stats` |
| `client.py` | `httpx` client with one method per endpoint |
| `cli.py` | `afdns` entry point, seed, demo |
| `schemas/` | Byte-identical copies of `../spec/schemas/` |

The data path is deliberate: signatures and digests are computed over canonical
bytes; the registry verifies before indexing; grants are signed by the root key
and verified locally by the seller. afDNS is not in the session after issuance.

## Security boundary

- **Dev key custody.** Organization and root private keys are stored unencrypted
  in SQLite. Anyone who can read the database can sign manifests and grants for
  those organizations. The database is gitignored; treat it as a secret and do
  not run this registry on a shared or public host.
- **Tokens are credentials.** `afdns seed` prints bearer tokens. They are not
  hashed in the client output, and they let the holder act as the organization
  for control-plane calls.
- **Demo output can contain a grant.** `afdns demo` prints the grant it issues.
  Treat that terminal output as a credential. `scripts/demo.sh` prints the
  claims and omits the compact JWS.
- **No payloads.** The registry stores manifests, memo terms, grant claims,
  revocation entries, and audit events. It never receives task data, documents,
  messages, or model inputs. `purpose` is bounded free text; do not put personal
  data in it.
- **Not production.** Single node, SQLite, no HA, no HSM, no tenant isolation,
  no production admission policy, and no TLS termination. Bind to `127.0.0.1`
  for development. The operated root has separate key custody and governance.
- **Proof of possession.** Grants carry `cnf` and are meant to be bound to a
  DPoP or mTLS key. The README and demo use a placeholder `jkt` because they do
  not open a seller session. A conforming seller rejects a grant with an
  unproven or mismatched `cnf`.
- **Revocation is eventual.** The signed list has a 30 s cache TTL. A seller
  that caches longer widens the window in which a revoked grant still works.
- **Audit survives revocation.** Revoking a memo or grant does not delete the
  authorization event.
- **UAP has no payment semantics.** There is no settlement, refund, GST, or
  chargeback in this implementation.

## Optimizations applied

- Conditional GET: `ETag`/`If-None-Match` returns `304` for stable search,
  manifest, resolve, and revocation responses.
- Cache safety: authenticated search and non-public manifests use
  `Cache-Control: private` with `Vary: Authorization`; the previous unconditional
  `public` header could let a shared cache replay one organization's result.
- Ed25519 private keys are parsed once and cached; signing no longer reloads
  the PEM for every grant.
- Response serialization uses `orjson`; the measured 5 KB search payload
  serialized about 13x faster, and the canonical bytes used for signatures stay
  on stdlib JSON.
- The signed revocation list is cached by version for 30 s, so repeated polls
  do not rebuild and re-sign an unchanged list.
- Added indexes for audit ordering, idempotency expiry, and memo pagination.
- `/readyz` checks the database; `/healthz` remains process liveness.
- MCP is served directly at `/mcp` (no redirect), and `tools/list` carries a
  60 s cache hint.

Not applied, for this single-node dev build:

- Multiple uvicorn workers. The bundled SQLite is 3.46.1, inside the
  WAL-reset corruption range fixed in 3.51.3. Upgrade SQLite before running
  multiple writers against one file.
- FTS5 and external search. Discovery is 4.9 ms p50 at 1,000 manifests; the
  measured crossover is not relevant for a dev database.
- PostgreSQL, HSM/KMS, edge signers, and multi-region topology. Those are
  production concerns, not laptop-dev changes.

See [`research/afdns-optimization/`](../research/afdns-optimization/) for the
evidence and the deferred items.

## Tests

```bash
.venv/bin/python -m pytest
```

98 tests pass at this revision: 19 core, 45 registry, 7 MCP, 24 HTTP, and 3
schema-sync checks. A single area:

```bash
.venv/bin/python -m pytest tests/test_<area>.py -q
```

Tests are grouped by area under `tests/`. Run the full suite before a release;
there is no load or production-scale claim.

## Experiments

The request-count, latency, and concurrency results are in
[`experiments/RESULTS.md`](experiments/RESULTS.md). Reproduce them with:

```bash
.venv/bin/python -m experiments.run_experiments \
  --iterations 100 --concurrency 16 --out experiments/results.json
```

The module map and trust boundaries are in
[`ARCHITECTURE.md`](ARCHITECTURE.md).

## Related

- [../spec/](../spec/) — protocol, manifest, discovery, memo, grant,
  revocation, MCP, errors, security, OpenAPI, schemas.
- [../docs/](../docs/) — architecture, governance, threat model, development.
- [examples/README.md](examples/README.md) — the two-org example and the
  consent walkthrough.
- `scripts/demo.sh` — the curl version of the demo with a temporary database.

The slide deck and PDF are a separate artifact in [../ppts/](../ppts/). They
are not built, served, or installed by this package.
