**Snapshot note:** the ten item files were produced before the final optimization pass. Their quoted baselines are the pre-optimization run; current measurements are in [`../../impl/experiments/RESULTS.md`](../../impl/experiments/RESULTS.md). The request counts, root causes, and recommendations remain the reference; absolute latency values differ.

This report covers the afDNS reference implementation on a single development laptop. It is not a production capacity study. The measured baseline and the recommendations are for the SQLite/Python build in `impl/`, not for the operated multi-region root described in the specification.

## What the measurements changed

The original 16-worker numbers overstated SQLite's role. A separate-process A/B and an in-process component breakdown show that the largest cost is single-process ASGI serialization: the registry call itself is sub-millisecond, while HTTP throughput stays near 100 requests/s and p50 grows with client count. SQLite's single writer and the Python `RLock` matter for writes, but they do not explain the 40x read-path penalty. Grant issuance is slower because Ed25519 signing and JSON serialization sit inside the writer's critical section; verification is CPU-bound but `cryptography` releases the GIL.

The practical read-scale lever is several worker processes. On this host, four workers recovered roughly 3x on concurrent reads. Do not enable that with the bundled SQLite 3.46.1: it is inside the WAL-reset corruption range fixed in 3.51.3. Upgrade SQLite first, then add a real app factory and re-run the process-split benchmark on an idle host.

## Applied in this build

- Private cache policy: authenticated search and non-public manifests now use `Cache-Control: private` and `Vary: Authorization`; the previous unconditional `public` header could let a shared cache replay one organization's filtered result.
- Conditional GET: stable `ETag`s and `If-None-Match` return `304` for search, manifest, resolve, and revocation responses.
- The signed revocation list is cached by version for 30 seconds.
- Ed25519 private keys are parsed once and cached; signing no longer reloads the PEM.
- `orjson` replaces stdlib JSON for HTTP response serialization; canonical bytes used for signatures stay on stdlib JSON.
- Indexes for audit ordering, idempotency expiry, and memo pagination.
- `/readyz` performs a real database read; `/healthz` remains liveness.
- MCP is served directly at `/mcp` (no 307), and `tools/list` carries a 60-second cache hint.

## Not applied, and why

- Multiple uvicorn workers: blocked by SQLite 3.46.1's WAL-reset bug. The fix is to upgrade SQLite to 3.51.3 or later, add an import-string app factory, then rerun the process-split benchmark.
- FTS5: measured 3x at 1,000 manifests and 6.4x at 10,000, but the report itself says the extra schema is not worth it below roughly 5,000 manifests. This laptop database is smaller.
- Removing the Python write `RLock`, hoisting signing out of the transaction, and a connection pool: these are valid P1 changes, but they need a call-site audit and concurrency tests. The safe version is behind an environment flag with a two-Registry test.
- PostgreSQL, HSM/KMS, edge signers, multi-region, Bloom filters, and token status lists: production concerns, out of scope for a dev/test laptop.

## Open security work

Two findings should be fixed before any shared deployment. DPoP proofs are verified for signature, freshness, and `jkt`, but their `jti` is not recorded for replay detection; RFC 9449 requires a bounded `(jkt, jti)` cache. The revocation-list client path also does not reject a lower version than the last seen, so a restored backup could replay an older list. Neither affects the local demo, and both are small, testable changes.

## Request counts

Resolve is 1 HTTP request; search plus resolve is 2; the full consent flow is 7; MCP with a pinned modern protocol is 3 requests for discover, list, and one call, 4 with auto-negotiation, and 5 with the legacy initialize handshake. A client pointed at `/mcp/` instead of `/mcp` adds a redirect per message; the server now exposes `/mcp` directly.

The PDF is generated from the ten structured result files in `results/`; each item names its evidence, expected gain, implementation steps, trade-offs, risks, and the experiment that would accept or reject it.
