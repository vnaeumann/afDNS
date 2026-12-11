# afDNS

**Status:** v0.1.0-draft specification with a runnable reference implementation in [`impl/`](impl/).
**Date:** 2026-11-20 (implementation added 2026-12-11)
**License:** Apache-2.0
**Initial operator:** NPCI

afDNS is a control plane for agent discovery, consent, and connection
authorization. Organizations keep their own agents, protocols, endpoints, and
sessions. afDNS publishes a signed manifest for each agent, indexes those
manifests, brokers a structured connection memo, issues a short-lived grant
after the seller accepts, and records the authorization event.

afDNS does not carry messages, inspect payloads, run agents, host models, hold
funds, or guarantee the quality of a seller's service.

```
Organization A                    Organization B
  agents, manifests,                agents, manifests,
  A2A / MCP / ARD / HTTP            A2A / MCP / ARD / HTTP
        │                                  │
        └──────────► afDNS ◄──────────────┘
                  root registry
                  names and delegation
                  discovery index
                  memo and consent
                  grants and revocation
                  authorization audit
        │                                  │
        └──── direct A2A / MCP / HTTP ─────┘
                 seller-controlled session
```

## What afDNS is

- A **common discovery contract**: one manifest can point at A2A Agent Cards,
  MCP servers, ARD catalogs, or plain HTTP/OpenAPI services.
- A **consent broker**: a structured memo records what the buyer wants, what
  data is involved, what it will cost in UAP, and whether the seller accepted.
- A **grant issuer**: a short-lived, audience-bound credential that the seller
  verifies locally. The grant authorizes a connection; it does not carry one.
- An **authorization audit**: who requested what from whom, when, under which
  policy version, and what was decided.
- A **delegation root**: afDNS delegates a namespace or index entry to an
  organization. The organization controls its agents. afDNS can delist the
  organization, with an appeal path.

## What afDNS is not

- Not a message relay, API gateway, or agent runtime.
- Not a payment system. `UAP` is a placeholder unit of account.
- Not a model provider or model router.
- Not a search engine that ranks agents by quality. Discovery is metadata
  retrieval; ranking is a separate product decision.
- Not a guarantee that a seller behaves. The grant proves authorization, not
  outcome.
- Not DNS for authorization. It borrows delegation, signed records, TTLs, and
  caching for discovery, but a DNS root does not decide who may connect to whom.
  See [`docs/explanations/006-dns-comparison.md`](docs/explanations/006-dns-comparison.md).
- Not a global DNS replacement. The namespace decision is open; the wire format
  uses opaque identifiers so it can change.

## Design principles

1. **Separate the control plane from the data plane.** afDNS authorizes;
   organizations connect directly.
2. **The origin owns the record.** Organizations sign their manifests. afDNS
   indexes and delegates; it does not rewrite agent claims.
3. **Consent before credential.** A memo is recorded before a grant is issued.
   Repeat pairs may auto-approve, but the memo remains.
4. **Cache content, not authority.** Manifests and search results are cacheable.
   Grants and revocation state are not.
5. **Protocol-agnostic discovery, not payload translation.** A2A, MCP, ARD, and
   HTTP remain separate runtime protocols.
6. **Pseudonymous by default.** The shared root keeps `user_ref`; raw user IDs
   stay in the tenant deployment.
7. **Open specification, operated root.** The protocol and client/server
   implementations are open source. The root keys, admission, and delisting
   policy are operated by the root authority.

## Reference implementation

A runnable build lives in [`impl/`](impl/): SQLite registry, MCP server, HTTP
API, Python client, CLI, 98 tests, and an experiment harness.

```bash
cd impl
uv venv
uv pip install --python .venv/bin/python -e '.[dev]'
.venv/bin/afdns init --db afdns.db
.venv/bin/afdns seed --db afdns.db
.venv/bin/afdns serve --db afdns.db --host 127.0.0.1 --port 8080
```

Use `afdns demo --db afdns.db` for the in-process flow. The HTTP and MCP
walkthroughs, security boundary, and module map are in
[`impl/README.md`](impl/README.md). Request counts and latency are in
[`impl/experiments/RESULTS.md`](impl/experiments/RESULTS.md).

## Document map

| Document | What it covers |
|---|---|
| [`docs/prd.md`](docs/prd.md) | Problem, users, use cases, scope, requirements, success measures |
| [`docs/architecture.md`](docs/architecture.md) | Components, control/data split, flows, deployment, failure modes |
| [`docs/governance.md`](docs/governance.md) | Admission, delisting, appeals, root key custody, change process |
| [`docs/threat-model.md`](docs/threat-model.md) | Assets, actors, threats, mitigations, residual risk |
| [`docs/scale-and-test-plan.md`](docs/scale-and-test-plan.md) | Functional, contract, security, and failure tests; no load testing yet |
| [`docs/dawn-profile.md`](docs/dawn-profile.md) | Provisional DAWN/IETF scope and submission position |
| [`docs/development.md`](docs/development.md) | Repositories, build order, developer experience, spec process, review, and release |
| [`docs/glossary.md`](docs/glossary.md) | Terms and acronyms |
| [`docs/explanations/`](docs/explanations/) | Comparisons, rejected alternatives, and trade-offs behind each decision |
| [`spec/`](spec/) | Protocol, manifest, discovery, memo, grant, revocation, MCP, errors, security, OpenAPI, schemas |
| [`impl/`](impl/) | Runnable reference implementation: SQLite registry, MCP server, HTTP API, client, CLI, tests, experiments |
| [`research/afdns-optimization/`](research/afdns-optimization/) | Measured optimization study, structured results, report, and PDF |
| [`diagrams/`](diagrams/) | Interactive architecture diagrams, implementation map, and sources |

## Repository plan

Three repositories, released separately:

| Repository | Contents | Status |
|---|---|---|
| `afdns-spec` | This documentation, protocol specification, and reference implementation in `impl/` | Current workspace |
| `afdns-mcp` | MCP server and Python client for agents and hosts | Implemented in `impl/`; separate repository planned |
| `afdns-dev-registry` | Single-node local registry for development and private deployments | Implemented in `impl/`; separate repository planned |

A compatibility matrix will pin each implementation to a spec version. The
root registry, its keys, and production operations are not open source.

## Reading order

- **Product and governance:** `docs/prd.md` → `docs/governance.md` → `docs/threat-model.md`
- **Engineering:** `docs/architecture.md` → `spec/protocol.md` → `spec/manifest.md` → `spec/memo.md` → `spec/grant.md`
- **Building and contributing:** `docs/development.md` → `CONTRIBUTING.md`
- **Running it:** `impl/README.md` → `impl/experiments/RESULTS.md`
- **Optimizing it:** `research/afdns-optimization/report.md`
- **Why:** `docs/explanations/README.md` for the decision index
- **DAWN:** `docs/dawn-profile.md`, provisional

## Scope of this draft

In scope:

- organization and agent identity at the control-plane level;
- signed, content-addressed manifests;
- discovery and resolution across A2A, MCP, ARD, and HTTP;
- structured memo and consent;
- entitlement and session grants;
- revocation, delisting, and authorization audit;
- an MCP server/client interface;
- a local registry for development and private deployments;
- a runnable reference implementation in [`impl/`](impl/): SQLite registry,
  MCP server, HTTP API, Python client, CLI, tests, and experiments.

Out of scope:

- message transport, sessions, and payloads;
- payments, settlement, refunds, GST, and chargebacks;
- marketplace ranking and advertising;
- agent runtime, model hosting, and model routing;
- production load and scale claims;
- a final namespace and DNS profile.

## License

Apache-2.0. Commercial use, modification, distribution, and private use are
permitted. The afDNS name and logo are not licensed by Apache-2.0; a separate
trademark policy will govern them. IETF draft text, when submitted, follows the
IETF Trust legal provisions rather than Apache-2.0.
