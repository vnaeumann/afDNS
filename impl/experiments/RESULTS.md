# afDNS implementation experiments — results

Measured 2026-12-11 on the reference implementation.

Environment:

- Python 3.14.4, Linux (WSL2), one uvicorn process, loopback HTTP.
- SQLite in WAL mode, `busy_timeout=5000`, one writer and per-thread readers.
- 100 iterations per sequential scenario; 16 concurrent clients for the
  concurrency scenarios. Each scenario seeds a fresh temporary database.
- The numbers include HTTP parsing and the loopback socket; they are not
  ASGI-only microbenchmarks.

Reproduce:

```bash
cd impl
.venv/bin/python -m experiments.run_experiments \
  --iterations 100 --concurrency 16 --out experiments/results.json
```

## Requests and latency by scenario

| Scenario | HTTP requests | p50 | p95 | p99 | Errors |
|---|---:|---:|---:|---:|---:|
| Resolve one agent | 1 per call | 2.30 ms | 2.91 ms | 3.01 ms | 0 |
| Search + resolve | 2 per iteration | 4.56 ms | 5.31 ms | 6.16 ms | 0 |
| Full consent flow | 7 per flow | 23.75 ms | 34.73 ms | 41.09 ms | 0 |
| Concurrent search (16 workers) | 400 total | 91.84 ms | 148.17 ms | 193.73 ms | 0 |
| Concurrent grant verify (16 workers) | 400 total | 104.84 ms | 213.21 ms | 264.80 ms | 0 |
| Concurrent grant issue (16 workers) | 50 total | 74.95 ms | 100.01 ms | 112.17 ms | 0 |
| Revocation + list | 2 per iteration | 10.91 ms | 13.12 ms | 15.63 ms | 0 |
| Search after 1,000 extra manifests | 1 per call | 4.87 ms | 5.63 ms | 6.07 ms | 0 |

The full consent flow is exactly:

1. `POST /v1/memos`
2. `GET /v1/memos/{id}` as the seller
3. `POST /v1/memos/{id}/respond` (accept)
4. `POST /v1/grants`
5. `POST /v1/grants/introspect`
6. `POST /v1/grants/{id}/revoke`
7. `GET /v1/revocations`

Mean consent-flow time is 25.56 ms, or about 3.5 ms per request. Grant issuance
is the expensive step; it signs the JWT and serializes the memo and audit writes.

## MCP request counts

MCP uses stateless Streamable HTTP at `/mcp/`. The probe measures one client
session and two tool calls:

| Step | HTTP requests |
|---|---:|
| Client initialize | 1 |
| `tools/list` | 1 |
| First `tools/call` | 1 |
| Second `tools/call` | 1 |
| Total for handshake + list + 2 calls | 4 |

A tool call costs one HTTP POST. There is no per-call initialize and no session
state, so the same request count holds after the handshake. The 11 advertised
tools are returned by `tools/list`.

## What the numbers show

### The read path is fast enough for a local registry

Resolve is 2.3 ms p50; search plus resolve is 4.6 ms p50; search against 1,000
extra manifests is 4.9 ms p50. The read path is dominated by SQLite and JSON
decoding, not by signature verification: manifests are verified when published
and the resolver checks the stored digest, delegation, expiry, and revocation.

### Consent is seven requests, not one

The control plane deliberately separates memo creation, seller acceptance, grant
issuance, introspection, revocation, and revocation-list fetch. The median full
flow is 23.8 ms locally. A client that tries to collapse this into one call
would either hide the seller's approval or lose the audit record.

### Concurrency is bound by Python and SQLite, not by the network

At 16 workers, search p50 rises from 4.6 ms (two requests, sequential) to 91.8
ms per request. Raw SQLite reads with 16 Python threads show the same shape
(0.03 ms at one thread, about 11 ms at 16). SQLite releases the GIL inside its
C calls, but row materialization, JSON work, and thread scheduling serialize.
The fix is process-level parallelism or an asynchronous database client, not a
finer-grained Python lock.

Grant verification and issuance are worse: both are CPU-bound on Ed25519 and
both cross the SQLite writer. Verify p50 is 104.8 ms and issue p50 is 75 ms at
16 workers. The single-process writer is the deliberate limit; the spec's
multi-region, delegated-signer design is not implemented.

### Revocation propagation is two requests and one signed list

Revoke plus fetch is 10.9 ms p50 because the revoke is idempotent on repeat and
the list is small. As the revocation set grows, the full-list serialization will
dominate; this implementation has no delta-compaction or Bloom filter yet.

## Fixes made from the experiments

These were found and repaired during the run:

1. **Per-request auth lock.** `resolve_token` read the org row under the global
   write lock, serializing every authenticated request. It now uses a
   thread-local read connection.
2. **Read lock on search and resolve.** `search_agents`, `resolve_agent`, and
   `get_manifest` now use WAL readers instead of the single writer connection.
   This exposed and fixed a bug where `_index_version` read from the main
   connection inside a read path.
3. **Introspection lock.** `introspect_grant` and read-only `verify_grant` use
   the read connection; `consume=True` still takes the writer lock.
4. **DPoP binding.** `verify_grant` no longer trusts the proof's own `htm` and
   `htu`; the caller must pass the actual request method and URI. A proof
   without them is rejected rather than accepted with a self-asserted binding.
5. **Grant issuer scheme.** The default issuer moved from
   `http://localhost:8080` to `https://afdns.local`, matching the grant schema's
   `^https://` constraint. `AFDNS_ISSUER` overrides it.
6. **Positional error messages.** `NotFound("memo not found")` used to set the
   error code to the message. The constructor now treats an unknown positional
   value as the message and uses the subclass's stable code.
7. **Private manifest by digest.** `GET /v1/manifests/{digest}` now checks the
   caller's visibility; a private or approved-peers manifest is not fetchable by
   digest by an unrelated organization.

## Remaining risks

- **Single writer.** Concurrent grant issuance is serialized by SQLite and the
  registry lock. The two-org local demo is fine; a production root needs a
  replicated log and delegated signers.
- **Search is `LIKE`, not FTS.** One thousand manifests search in 5 ms; the
  crossover is unmeasured. Add SQLite FTS5 or an external index before 10k+.
- **Verification in the registry.** The seller should verify locally. The
  introspection endpoint is a convenience and a shared bottleneck; do not put
  it on the per-connection hot path.
- **Revocation list growth.** The list is returned in full. Add deltas,
  snapshots, or a Bloom filter for large sets.
- **MCP redirect.** `POST /mcp` returns 307 to `/mcp/`; configure `/mcp/` or
  follow redirects.
- **Dev key custody.** Tokens and private keys are plaintext in SQLite. Do not
  expose the registry beyond loopback.
