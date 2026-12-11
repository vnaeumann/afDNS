# 017 — No Load Testing in the First Draft

## Decision

Do not load-test or claim scale in the first documentation phase. Test
functional behavior, contracts, security, and failure handling at small scale.
Add load testing only after the protocol stabilizes.

## Context

A protocol draft invites performance claims: cached resolve latency, grant
issuance per second, revocation propagation, and so on. Those numbers are
tempting in a proposal and dangerous when they are measured on a laptop with
synthetic data and a single process.

The first risks are not throughput. They are:

- a memo state machine that allows an invalid transition;
- a grant that is accepted for the wrong audience;
- a revocation that does not propagate;
- a manifest that is served stale;
- a cross-tenant query that leaks.

A load test does not catch those.

## Options

| Option | What it proves | Risk |
|---|---|---|
| **Load test now** | A number, on an unbuilt system | False confidence; time spent on infrastructure |
| **Functional/security tests first** | Correct state machines and trust boundaries | No scale evidence |
| **No tests at all** | Nothing | Unacceptable |

## Why this choice

- The protocol had no implementation when this decision was written. A load
  test of a draft is a test of a prototype, not the design.
- The state machine and the grant verification are the hard parts. They are
  cheap to test and expensive to get wrong.
- Load numbers without a stable request shape, storage model, and key
  management are not comparable across runs.
- Saying “not load-tested” is more credible than publishing a laptop benchmark.

## Trade-offs

- The proposal cannot claim a throughput or latency target.
- Reviewers may ask for scale evidence. Answer with the test plan and the
  future model, not a fabricated number.
- A production pilot will need load tests before it goes live. This decision
  defers them; it does not reject them.

## When to revisit

When the manifest, memo, and grant schemas are stable and a reference
implementation exists. Then define the load model: orgs, agents, reads, grant
issuance, verification, writes, cache hit ratio, and failure injection. Test
each path separately. Do not publish a single blended “requests per second”
number.

## Current status

The reference implementation now runs bounded diagnostic experiments: 100
iterations per sequential path and 16 concurrent clients on a loopback socket.
They measure request counts and latency, not capacity, and they make no SLO
claim. See
[`../../impl/experiments/RESULTS.md`](../../impl/experiments/RESULTS.md). The
decision to defer production load testing stands.
