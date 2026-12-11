# afDNS implementation experiments — results

Measured 2026-12-11 on the reference implementation, after the cache, crypto,
revocation, index, and MCP changes described below.

Environment:

- Python 3.14.4, Linux (WSL2), 8 vCPU, SQLite 3.46.1.
- Two harnesses:
  - `run_experiments.py` runs uvicorn and the `httpx` client in one process.
    It gives exact HTTP request counts, but the client, event loop, and registry
    share one GIL. Do not use its concurrency latency as a server capacity
    number.
  - `process_bench.py` starts `afdns serve` in a separate OS process and drives
    it over loopback. Its latency is the primary number for concurrency.
- 100 iterations per sequential scenario; 16 concurrent client threads for the
  concurrency scenarios. Each scenario seeds a fresh temporary database.

Reproduce:

```bash
cd impl
.venv/bin/python -m experiments.run_experiments \
  --iterations 100 --concurrency 16 --out experiments/results.json
.venv/bin/python -m experiments.process_bench \
  --iterations 100 --concurrency 16 --out experiments/process_results.json
```

## Requests and latency by scenario

| Scenario | HTTP requests | Process p50 | Process p95 | In-process p50 |
|---|---:|---:|---:|---:|
| Resolve one agent | 1 per call | 3.08 ms | 3.88 ms | 2.40 ms |
| Search + resolve | 2 per iteration | 6.02 ms | 8.36 ms | 5.04 ms |
| Full consent flow | 7 per flow | 30.44 ms | 36.66 ms | 25.42 ms |
| Concurrent search, 16 workers | 400 total | 85.93 ms | 109.75 ms | 98.67 ms |
| Concurrent grant verify, 16 workers | 400 total | 96.25 ms | 113.70 ms | 99.06 ms |
| Concurrent grant issue, 16 workers | 50 total | 46.32 ms | 89.56 ms | 99.24 ms |
| Revocation + list | 2 per iteration | — | — | 6.79 ms |
| Search after 1,000 extra manifests | 1 per call | 5.22 ms | 5.75 ms | 5.37 ms |

The full consent flow is exactly:

1. `POST /v1/memos`
2. `GET /v1/memos/{id}` as the seller
3. `POST /v1/memos/{id}/respond` (accept)
4. `POST /v1/grants`
5. `POST /v1/grants/introspect`
6. `POST /v1/grants/{id}/revoke`
7. `GET /v1/revocations`

## MCP request counts

MCP 2.x Streamable HTTP:

| Client mode | Requests for discover + tools/list + one call |
|---|---:|
| Pinned `2026-07-28` | 3 |
| Auto-negotiation | 4 |
| Legacy initialize handshake | 5 |
| Auto-negotiation, URL `/mcp/` (redirect per message) | 6 |

The server now exposes `/mcp` directly; `/mcp/` still redirects. `tools/list`
carries a 60-second cache hint, so a client that caches it avoids refetching the
10 KB catalog. JSON-RPC batching is not available in MCP 2025-06-18 or later.

## What the numbers show

### The single-process ASGI stack, not SQLite, sets the read ceiling

A sequential HTTP search is about 8 ms p50, while the `registry.search_agents`
call inside it is 0.5–0.9 ms. At 16 clients, HTTP p50 grows with concurrency
while throughput stays near 100 requests/s; the same registry call from 16
threads reaches about 2,183 requests/s. SQLite releases the GIL in `sqlite3_step`;
the cost is Python-side object materialization, JSON, FastAPI dependency
resolution, and threadpool hops inside one process.

A separate-process run at 4 worker processes recovered roughly 3x on concurrent
reads in the deployment experiment. This build does not enable multiple workers:
SQLite 3.46.1 is inside the WAL-reset corruption range fixed in 3.51.3. Upgrade
SQLite before testing that topology.

### The writer lock matters for writes, not for the 40x read gap

Removing the Python `RLock` for file databases measured 2.7x on small write
transactions in isolation, but it also removes an in-process ordering guarantee.
The safe next step is to hoist Ed25519 signing and JSON work out of
`BEGIN IMMEDIATE`, not to delete the lock blindly. Grant issuance holds the
writer for the JWS sign and the memo/audit writes; grant verification is CPU-
bound but `cryptography` releases the GIL.

### Revocation polling is now cheap on unchanged versions

The signed list is cached by version for 30 seconds. The earlier per-request
rebuild re-read the table, re-encoded JCS, and re-signed Ed25519. At 1,000
entries that was 156 ms p50; at 10,000 it was 2.05 s. The cache removes that
from the steady-state poll path. Deltas via `since=` remain small (single-digit
milliseconds in the research measurements).

### Cache headers were a privacy bug, not just a speed knob

The previous build sent `Cache-Control: public, max-age=30` on authenticated
search results and `public, max-age=86400, immutable` on manifests whose body
depended on the caller's visibility. A shared cache could replay one
organization's filtered result to another. Search and non-public manifests now
send `private` and `Vary: Authorization`; public manifests remain
`public, immutable`. Stable `ETag`s and `If-None-Match` return 304.

## Fixes made

- `ETag`/`If-None-Match` handling for search, manifest, resolve, and revocation;
  private cache policy with `Vary: Authorization`.
- Version-keyed revocation list cache for 30 seconds.
- Cached Ed25519 private-key parsing.
- `orjson` for HTTP response serialization; canonical signed bytes stay on
  stdlib JSON.
- Indexes for audit ordering, idempotency expiry, and memo pagination.
- `/readyz` performs a database read; `/healthz` stays liveness.
- MCP served at `/mcp` without a redirect; `tools/list` cache hint.
- Separate-process benchmark harness.

## Remaining work

- **Multi-worker is blocked** by SQLite 3.46.1. Upgrade to 3.51.3+, add an
  import-string app factory, then re-run the 1/2/4/8 worker read test.
- **FTS5 is deferred.** It measured 3.0x at 1k and 6.4x at 10k, but the text
  scan is not the whole query cost and the schema is not worth it below about
  5,000 manifests. Revisit when a dev database crosses that.
- **DPoP replay detection is missing.** `verify_dpop` checks signature,
  freshness, and `jkt`, but no caller records `(jkt, jti)`. RFC 9449 requires a
  bounded replay cache. This is a security fix, not a throughput change.
- **Revocation version rollback is not rejected** by a client that has seen a
  newer list. Add the monotonic check.
- **`grant_uses` has no retention.** It grows one row per consumed grant; prune
  on `exp + clock skew`, not `used_at`.
- **PostgreSQL, HSM/KMS, edge signers, and multi-region** remain production
  work. This is a single-node development registry.

The full evidence, ranked recommendations, and per-item trade-offs are in
[`../../research/afdns-optimization/report.md`](../../research/afdns-optimization/report.md).
