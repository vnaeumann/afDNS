# afDNS reference implementation — build contract

Status: implementation draft. The normative contract is in `../spec/`; this
file fixes the Python module boundaries so parallel work does not collide.

## Layout and ownership

```
impl/
  pyproject.toml                  # owner: lead, do not edit
  src/afdns/
    __init__.py                   # owner: lead, do not edit
    schemas/*.json                # copied from ../spec/schemas, do not edit
    errors.py                     # core agent
    ids.py                        # core agent
    timeutil.py                   # core agent
    canonical.py                  # core agent
    crypto.py                     # core agent
    models.py                     # core agent
    validation.py                 # core agent
    store.py                      # registry agent
    audit.py                      # registry agent
    memo.py                       # registry agent
    grant.py                      # registry agent
    revocation.py                 # registry agent
    registry.py                   # registry agent
    tools.py                      # mcp agent
    mcp_server.py                 # mcp agent
    http_api.py                   # http agent
    client.py                     # http agent
    cli.py                        # http agent
  tests/                          # each agent adds only its named test files
  examples/                       # docs agent
  experiments/                    # bench agent (wave 2)
```

Do not edit another agent's files. If an interface is wrong, report it rather
than changing the other module.

Python: `impl/.venv/bin/python`. Install already done. Run tests with
`impl/.venv/bin/python -m pytest tests/test_<area>.py -q`.

## Error model (`errors.py`)

```python
class AfdnsError(Exception):
    code: str
    message: str
    http_status: int = 400
    retryable: bool = False
    details: dict | None = None
    def to_problem(self, request_id: str | None = None) -> dict: ...

class Unauthorized(AfdnsError): ...       # 401
class Forbidden(AfdnsError): ...          # 403
class NotFound(AfdnsError): ...           # 404
class Conflict(AfdnsError): ...           # 409
class Gone(AfdnsError): ...               # 410
class RateLimited(AfdnsError): ...        # 429
class DependencyUnavailable(AfdnsError):  # 503
class InternalError(AfdnsError): ...      # 500
```

Error codes are exactly those in `../spec/errors.md`. `to_problem()` returns
RFC 9457 fields: `type`, `title`, `status`, `code`, `detail`, `request_id`,
`retryable`, optional `details`.

## Core (`ids.py`, `timeutil.py`, `canonical.py`, `crypto.py`, `validation.py`)

- `ids.new_id(prefix) -> str`: Crockford ULID, e.g. `org_01J...`, `agt_...`,
  `memo_...`, `grt_...`, `rev_...`, `evt_...`, `ent_...`.
- `ids.parse_agent_ref(ref) -> (org_id, agent_id)` for
  `urn:afdns:agent:<org_id>:<agent_id>`.
- `timeutil.now() -> datetime` (UTC) and `timeutil.rfc3339(dt) -> str`.
- `canonical.canonical_bytes(obj) -> bytes`: RFC 8785-compatible for the
  documents in this spec. Integers, strings, booleans, null, arrays, objects.
  Raise `ValueError` on floats that cannot be represented exactly; the spec
  uses integer UAP amounts.
- `canonical.digest(obj) -> str`: `sha256:` + lowercase hex.
- `crypto.generate_key() -> (private_pem, public_jwk)` Ed25519; JWK has
  `kty`, `crv`, `x`, `kid` (SHA-256 thumbprint).
- `crypto.sign_jws(payload: bytes, private_pem: str, kid: str, typ: str) -> str`
  compact JWS, `alg=EdDSA`.
- `crypto.verify_jws(token: str, public_jwk: dict) -> bytes` raises
  `AfdnsError(code="invalid_signature")`.
- `crypto.jwk_thumbprint(jwk) -> str` RFC 7638.
- `crypto.dpop_thumbprint(jwk) -> str` (same as JWK thumbprint for OKP).
- `crypto.verify_dpop(proof: str, *, htm: str, htu: str, jkt: str,
  max_age_seconds: int = 300) -> dict` verifies header JWK, `htm`, `htu`,
  `iat`, and `jkt`. Raises `AfdnsError(code="grant_proof_invalid")`.
- `validation.load_schema(name) -> dict` loads `schemas/<name>.schema.json`.
- `validation.validate_manifest(manifest)`, `validate_memo(memo)`,
  `validate_grant(claims)` raise `AfdnsError(code="invalid_request")` with
  `details` from `jsonschema`.

Do not add a dependency for JCS or ULID. `cryptography` and `jsonschema` are
installed.

## Models (`models.py`)

Dataclasses or TypedDicts for `Manifest`, `Memo`, `GrantClaims`,
`RevocationList`, `AuditEvent`. Keep JSON field names snake_case. Do not
invent fields not in the schemas.

## Store and registry (`store.py`, `registry.py`, `memo.py`, `grant.py`,
`revocation.py`, `audit.py`)

`Registry` is the only service the MCP and HTTP layers call. Open one SQLite
database per process, WAL mode, `busy_timeout=5000`, and serialize writes with
a `threading.RLock` or a connection-per-operation. SQLite JSON1 is available.

Public API:

```python
class Registry:
    def __init__(self, db_path, *, issuer="http://localhost:8080",
                 clock: Callable[[], datetime] | None = None,
                 admin_token: str | None = None): ...
    def close(self) -> None
    def create_root_key(self) -> str
    def admit_org(self, name, *, dns_name=None, token=None) -> dict
    def get_org(self, org_id) -> dict
    def list_orgs(self) -> list[dict]
    def resolve_token(self, token) -> str
    def jwks(self) -> dict
    def delist_org(self, org_id, reason_code="org_delisted") -> dict
    def publish_manifest(self, org_id, manifest, *, sign=True) -> dict
    def get_manifest(self, digest) -> dict
    def resolve_agent(self, agent_ref, *, protocol=None, viewer_org=None) -> dict
    def search_agents(self, *, query=None, capability=None, protocol=None,
                      service_type=None, org_id=None, max_price_uap=None,
                      cursor=None, limit=20, viewer_org=None) -> dict
    def withdraw_agent(self, org_id, agent_id, reason_code="agent_withdrawn") -> dict
    def request_connection(self, buyer_org, *, seller_org_id, seller_agent_id,
                           purpose, scopes, data_classes=(),
                           requested_ttl_seconds=3600, max_calls=100,
                           price_ack=None, approval="human", callback=None,
                           user_ref=None, idempotency_key=None) -> dict
    def get_memo(self, actor_org, memo_id) -> dict
    def list_memos(self, actor_org, *, role=None, state=None, cursor=None,
                   limit=20) -> dict
    def respond_to_memo(self, actor_org, memo_id, *, action,
                        approved_ttl_seconds=None, counter=None,
                        idempotency_key=None) -> dict
    def cancel_memo(self, actor_org, memo_id, *, reason_code=None) -> dict
    def expire_memos(self) -> int
    def issue_grant(self, actor_org, *, memo_id, cnf,
                    requested_ttl_seconds=None, idempotency_key=None) -> dict
    def verify_grant(self, grant, *, expected_audience=None,
                     expected_agent_id=None, consume=False, dpop_proof=None,
                     mtls_thumbprint=None, viewer_org=None) -> dict
    def introspect_grant(self, actor_org, grant) -> dict
    def revoke_grant(self, actor_org, grant_id, *,
                     reason_code="buyer_revoked") -> dict
    def report_connection(self, actor_org, *, memo_id, grant_id, outcome,
                          receipt_digest=None, error_code=None,
                          idempotency_key=None) -> dict
    def revocation_list(self, since=None) -> dict
    def audit_events(self, actor_org, *, event_type=None, org_id=None,
                     agent_id=None, memo_id=None, grant_id=None, since=None,
                     until=None, cursor=None, limit=50) -> dict
```

Return shapes follow the spec examples. `publish_manifest` returns
`{"manifest": envelope, "digest": ..., "agent_ref": ...}`. `resolve_agent`
returns `{"agent_ref", "digest", "manifest", "pointer_ttl_ms",
"revocation_status", "resolved_at"}`. `issue_grant` returns `{"grant_id",
"grant", "claims", "expires_at"}`. `verify_grant` returns `{"status", "claims",
"revocation_version", "reason"?}`. `revocation_list` returns the signed list
object. `audit_events` returns `{"items", "next_cursor", "has_more"}`.

Rules that must be enforced (tests will check):

- Manifest: schema validation, org admitted, org key active, digest matches,
  immutable per digest, `agent_id` stable, expires_at in the future, pointer
  moves atomically, old digest still fetchable, revoked/withdrawn hidden.
- Search: deterministic order, filters, pagination, visibility, only active
  non-revoked manifests, digest and `ttl_ms`.
- Memo: states per `spec/memo.md`; buyer creates, seller views/accepts/denies/
  counters; counter cannot expand scope, TTL, or calls; buyer accepts a
  counter; accepted terms immutable; expired memo cannot issue; idempotency.
- Grant: issued only from accepted memo; buyer is caller; audience and agent
  bound; TTL <= approved and <= 86400; `cnf` required; JWT signed by root;
  `jti` unique; verify checks signature, iss, aud, agent, exp, cnf,
  revocation; `consume=True` records first use and rejects replay.
- Revocation: signed list, monotonic version, 30 s TTL, grant/key/agent/org
  types, delisting revokes grants and removes discovery, audit survives.
- Audit: every state change emits an append-only event; no payloads; filters.
- Idempotency: same key + same request returns the stored response; different
  request returns `idempotency_conflict`.

Dev key custody: private keys in the SQLite database. This is explicitly
not production; document it.

## MCP (`tools.py`, `mcp_server.py`)

`tools.py`:

```python
class AfdnsTools:
    def __init__(self, registry: Registry, *, default_org=None,
                 root_url="http://localhost:8080"): ...
    def actor(self, headers: Mapping[str, str] | None) -> str
    def search_agents(self, actor_org, ...) -> dict
    # one method per MCP tool, same arguments as the registry methods
```

`mcp_server.py`:

```python
def create_mcp(registry: Registry, *, default_org=None) -> MCPServer:
    # mcp 2.x: from mcp.server.mcpserver import MCPServer, Context
    # register tools with @mcp.tool()
    # tool functions take ctx: Context, resolve actor from ctx.headers
    # return dicts
```

- Server name `afdns`, version `0.1.0`.
- Tools: `search_agents`, `resolve_agent`, `request_connection`, `get_memo`,
  `list_memos`, `respond_to_memo`, `cancel_memo`, `issue_grant`,
  `verify_grant`, `revoke_grant`, `report_connection`.
- Transport: `mcp.streamable_http_app(stateless_http=True, json_response=True)`
  and stdio via `mcp.run("stdio")`.
- If no `Authorization` header and `default_org` is set, use it (stdio dev).
  Otherwise raise `Unauthorized`.
- A token is mapped to one organization by `registry.resolve_token`.

## HTTP (`http_api.py`, `client.py`, `cli.py`)

- FastAPI app factory `create_app(registry, mcp_app=None) -> FastAPI`.
- Routes exactly match `../spec/openapi.yaml`, including `/v1/agents`,
  `/v1/agents/{org_id}/{agent_id}`, `/v1/manifests/{digest}`, `/v1/memos`,
  `/v1/memos/{memo_id}`, `/v1/memos/{memo_id}/respond`,
  `/v1/memos/{memo_id}/cancel`, `/v1/grants`, `/v1/grants/introspect`,
  `/v1/grants/{grant_id}/revoke`, `/v1/connections/report`,
  `/v1/revocations`, `/.well-known/afdns/jwks.json`.
- Bearer token auth; `application/problem+json` errors; `X-Request-Id`.
- Request-counting middleware exposes `GET /__stats` (dev only) with
  `{requests, by_route, by_status, total_ms, p50_ms, p95_ms}`. This is used by
  the experiments; keep it cheap.
- `client.py`: `AfdnsClient(base_url, token)` using `httpx`, one method per
  tool/endpoint.
- `cli.py`: argparse entry point:
  - `afdns init --db`
  - `afdns seed --db` (creates two orgs, three agents, prints tokens)
  - `afdns serve --db --host --port` (HTTP + MCP at `/mcp`)
  - `afdns mcp --db --org <org_id>` (stdio)
  - `afdns demo --db` (publish, search, memo, accept, grant, verify, revoke)
  - `afdns publish --db --org --manifest`
  - `afdns search --db --query`
  - `afdns resolve --db --agent-ref`

## Seed data

Two orgs: `Bank A` and `Bank B`. Three agents:

1. Bank B `Dispute Resolution Agent`, capabilities `dispute.resolve`, protocols
   a2a + mcp, price UAP 12 per_call, visibility public.
2. Bank B `KYC Verification Agent`, capabilities `kyc.verify`, protocol mcp,
   price UAP 5 per_call, visibility public.
3. Bank A `Account Summary Agent`, capabilities `account.summary`, protocol
   http, visibility public.

The seed creates keys, manifests, and tokens. `demo` then runs the memo/grant
flow with Bank A as buyer and Bank B as seller.

## Integration rules

- Use only stdlib + listed dependencies.
- No network calls in the registry.
- Keep functions small and testable; tests use a temp SQLite path and a fixed
  clock where time matters.
- Never log grants, private keys, or bearer tokens.
- Add docstrings only where the contract is not obvious.
- Do not reformat the spec docs.
