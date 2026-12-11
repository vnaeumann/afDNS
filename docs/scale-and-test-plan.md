# Test and Scale Plan — afDNS

| Field | Value |
|---|---|
| Document | Test and scale plan |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Functional and security tests implemented in `../impl/tests/`; load testing deferred |
| Related | `prd.md`, `architecture.md`, `../spec/protocol.md` |

## 1. Scope

This draft defines functional, contract, security, and failure tests. It does
**not** define load, soak, or capacity tests. No latency, throughput, or
availability number in this document is a measured claim.

The goal is to prove the protocol's state machines and trust boundaries, not to
prove production scale.

## 2. Test paths

| Path | What must work | Failure cases |
|---|---|---|
| **P1 Resolve/search** | Query by text, capability, protocol, service type; resolve digest; pagination; cache hints | Stale pointer, digest mismatch, revoked agent, oversized result, hot query |
| **P2 Memo/consent** | Request, view, counter, accept, deny, expire, auto-approve repeat | B offline, duplicate request, concurrent accept, revoke during memo, expired approval |
| **P3 Grant issue** | Claims, audience, scope, TTL, idempotency, proof-of-possession binding | Duplicate request, policy store down, HSM error, TTL beyond cap |
| **P4 Grant verify** | Signature, `aud`, `exp`, `jti`, `cnf`, revocation, clock skew | Forged signature, wrong audience, expired, replay, revoked key, clock skew |
| **P5 Publish/update/revoke** | Signed publish, new digest, tombstone, key rotation, delisting | Duplicate publish, out-of-order update, rollback, partition, revoked key |
| **P6 Audit** | Append-only event, dedupe, query by org/agent/memo/grant | Duplicate event, missing event, clock skew, cross-tenant query |

P2 is added to the original five because the memo is a distinct state machine
and the most likely source of consent bugs.

## 3. Functional and contract tests

### 3.1 Manifest

- Valid manifest passes schema validation; a missing required field fails with
  a stable error.
- A changed byte breaks the digest.
- An invalid signature is rejected.
- An expired manifest is not returned as fresh.
- An unknown protocol type is preserved but not resolved as a supported one.
- A manifest with an oversized field or excessive nesting is rejected.

### 3.2 Discovery

- A query returns deterministic results for the same index version.
- Pagination does not duplicate or skip entries when the index changes between
  pages.
- A result carries a digest, `ttlMs`/cache header, and a stable agent reference.
- A revoked agent is absent from search and resolve.
- A query for an unknown agent returns a stable not-found error.

### 3.3 Memo

- The state machine rejects every transition not in the allowed set.
- A counter-offer narrows scope or TTL; an expansion is rejected.
- A memo cannot be accepted by an organization other than the seller.
- A duplicate request with the same idempotency key returns the same memo.
- An expired memo cannot produce a grant.
- An auto-approved memo records the policy version and approver.

### 3.4 Grant

- A grant is rejected with the wrong `aud`, wrong `agent_id`, expired `exp`,
  replayed `jti`, missing `cnf`, or revoked `jti`.
- A grant issued from a denied or expired memo is rejected.
- The TTL cannot exceed the approved memo TTL or the 24-hour cap.
- A grant for one seller cannot be used at another seller.
- The seller's verification path does not need a network call in local mode.

### 3.5 Revocation

- Revoking a grant makes it unusable after the seller refreshes the list.
- Revoking an org key invalidates manifests signed by that key.
- Delisting removes the org's index entries and revokes its grants.
- Audit records survive revocation and delisting.

### 3.6 MCP interface

- `tools/list` is deterministic and cacheable.
- Every tool in `../spec/mcp.md` returns the documented shape: search, resolve,
  memo read/respond/cancel, grant issue/verify/revoke, and report.
- A request without protocol version or client capabilities is rejected.
- A grant result is never cached.
- A consent step that needs a human returns `input_required` and succeeds on
  retry with `inputResponses`.

## 4. Security tests

| Test | Expected |
|---|---|
| Forged manifest signature | Rejected |
| Manifest signed by a revoked key | Rejected |
| Grant with `aud` of another seller | Rejected |
| Grant replay with the same `jti` | Rejected after first use |
| Grant without `cnf` proof | Rejected when proof is required |
| Token passthrough to an upstream API | Must not occur; test the seller adapter |
| SSRF through a manifest endpoint URL | Blocked by scheme/host policy |
| Oversized JSON or deeply nested schema | Rejected within limits |
| Cross-tenant audit query | Denied |
| Delisted org still resolvable | Not resolvable |
| Memo accepted by a non-seller | Denied |
| Raw user ID in the shared root | Not present; `user_ref` only |

## 5. Failure-injection tests

- Root read path unavailable: cached manifests and resolve results continue
  until TTL; new resolves fail closed.
- Grant signer unavailable: pre-approved edge signer issues until its key
  expires; new pairs fail.
- Revocation service unavailable: seller uses the last signed list; grants
  expire by TTL; high-risk mode fails closed.
- Region partition: writes fail over; no split-brain grants.
- Clock skew: `iat`/`exp` validation uses a bounded skew; expired grants still
  fail.
- Key rotation: old key remains valid for a documented overlap; new grants use
  the new key.
- Duplicate memo acceptance: exactly one grant is issued.
- Revocation during an active session: seller stops on next check; the audit
  record shows the revocation time.

## 6. Test harness

Implemented in [`../impl/tests/`](../impl/tests/):

- **pytest** for unit, contract, registry, MCP, and HTTP tests.
- **JSON Schema validators** for manifest, memo, and grant.
- **A deterministic fixture set**: two orgs, three agents, one human-approved
  memo, one auto-approved repeat, one revoked grant.
- **A local registry** so the tests do not need the operated root.
- **httpx/FastAPI TestClient** for the HTTP binding and **mcp.Client** for the
  MCP binding.

Not built yet: Hypothesis state-machine fuzzing, Toxiproxy network faults, and
a load generator. Do not add Locust/k6 until the functional suite is stable.

## 7. Acceptance criteria

1. All P1–P6 functional tests pass with the local registry.
2. Every negative case in the security table returns a stable error.
3. A grant issued after memo acceptance cannot be reused after revocation,
   beyond the documented refresh window.
4. Delisting removes discovery and grants but preserves audit.
5. The MCP tools conform to the spec's request/response and cache rules.
6. The test suite runs without the operated root or any paid service.
7. The README states “not load-tested” and makes no scale claim.

Status: 95 tests pass against the local registry in `impl/`. The concurrency
experiments are in [`../impl/experiments/RESULTS.md`](../impl/experiments/RESULTS.md);
they are measurements, not service-level commitments.

## 8. Future scale work

When load testing is authorized, define:

- orgs, agents, manifests, and manifest size;
- search/resolve reads per second;
- grant issuance and verification per second;
- publish/update/revoke writes per second;
- cache hit ratio and hot-agent skew;
- p50/p95/p99 latency, error rate, saturation, and cost per operation.

Test reads, grant issuance, grant verification, writes, and audit ingestion
separately. The DNS analogy covers reads and delegation, not per-connection
authorization. See `explanations/006-dns-comparison.md`.
