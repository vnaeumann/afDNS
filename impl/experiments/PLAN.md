# afDNS implementation experiments

Goal: measure the reference implementation, count HTTP requests per scenario,
and find the first real bottlenecks. Results go in `RESULTS.md`.

## Scenarios

| # | Scenario | Requests expected | What it measures |
|---|---|---|---|
| 1 | Resolve one agent | 1 | Manifest read path, signature/digest verification, pointer lookup |
| 2 | Search then resolve | 2 | Index query, pagination, cache hint, second read |
| 3 | Full consent flow | 7 | Memo create, seller read, accept, grant issue, introspect, revoke, revocation list |
| 4 | MCP one tool call | 2-4 | MCP initialize + tool call frames over Streamable HTTP |
| 5 | MCP full flow | 20-35 | Every consent step through MCP, including auth headers |
| 6 | Concurrent search | N | Read scaling, SQLite read concurrency |
| 7 | Concurrent grant issue | N | Write contention, signing cost, idempotency table |
| 8 | Concurrent grant verify | N | Local verification cost and replay table |
| 9 | Revocation propagation | 2 | Revoke write, signed list read |
| 10 | Large index search | 1 | Search with 10k manifests, LIKE and JSON1 filters |

## Metrics

- HTTP requests per scenario (counted at the ASGI layer and by `/__stats`).
- Wall-clock latency p50/p95/p99, mean, min, max.
- Throughput for concurrent scenarios (operations/second).
- Error rate and failure modes.
- DB size and row counts after the run.

## Method

- Use an in-process ASGI transport for request counts (exact, no network noise)
  and a live `uvicorn` server for end-to-end timings.
- Seed a temp SQLite database; never touch a working database.
- Warm up each path once before timing.
- Run 100 iterations for p95, 500+ for concurrent scenarios.
- Freeze time where expiry matters; otherwise use real time.
- Report the command, Python version, machine class, and whether numbers are
  ASGI-only or include a loopback socket.

## Known risks to probe

- SQLite write serialization under concurrent grant issuance.
- MCP stateless mode: does each tool call need a fresh initialize?
- Token-to-org lookup on every request.
- Redundant manifest signature verification on resolve.
- JCS/Ed25519 cost per grant.
- Search performance without an FTS index.
- Revocation list growth and full-list serialization.
- Idempotency table growth and cleanup.
