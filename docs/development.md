# Development, Repositories, and Spec Process

| Field | Value |
|---|---|
| Document | Development, release, and specification process |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Reference implementation in `impl/`; separate implementation repositories planned |
| Related | `explanations/011-three-repos-open-core.md`, `../CONTRIBUTING.md`, `../spec/README.md` |

## 1. What is open, what is operated

| Artifact | Why open | Repository |
|---|---|---|
| Protocol, schemas, OpenAPI | Adoption and review | `afdns-spec` |
| MCP server and Python client | Lets an agent host use afDNS | `afdns-mcp` |
| Local single-node registry | Lets a team run the system without the root | `afdns-dev-registry` |
| Examples and conformance tests | Proves the protocol and shortens onboarding | `afdns-spec` (`impl/examples/`, `impl/tests/`) and `afdns-mcp` (`tests/`) |
| Reference implementation | MCP server, HTTP API, client, CLI, local registry | `impl/` (split into `afdns-mcp` and `afdns-dev-registry` later) |

What stays operated:

- the root registry's admission and delisting policy;
- root signing keys and HSM operations;
- the production transparency log and its retention;
- any commercial marketplace, billing, or settlement;
- member contracts, pricing, and dispute records.

The code is not the moat. The trust anchor, governance, and operation are. A
fork of the MCP server is a feature, not a leak.

## 2. Repositories

### `afdns-spec`

- `README.md`, `docs/`, and `spec/` (including `spec/schemas/` and
  `spec/openapi.yaml`).
- Decision records in `docs/explanations/`.
- The DAWN profile.
- The reference implementation in `impl/`; no executable code in `spec/` or
  `docs/`.

### `afdns-mcp`

- MCP server: `search_agents`, `resolve_agent`, `request_connection`,
  `get_memo`, `list_memos`, `respond_to_memo`, `cancel_memo`, `issue_grant`,
  `verify_grant`, `revoke_grant`, `report_connection`.
- Python client for buyers, sellers, and hosts.
- Grant verifier with DPoP and mTLS support.
- A local policy adapter that can run without the operated root.
- Tests, a Dockerfile, and a `docker-compose.yml` for the two-org example.
- Security defaults: authentication required, no permissive CORS, no secrets in
  the image.

### `afdns-dev-registry`

- Single-node registry with SQLite.
- Local keys and `.test` namespace.
- Publish, search, resolve, memo, grant, revoke.
- A CLI for seeding two orgs and three agents.
- Explicitly not for production: no HA, no HSM, no multi-tenant isolation.

### Examples (in `afdns-spec`)

- Bank A, Bank B, and a third agent.
- A human-approved memo and an auto-approved repeat.
- A direct A2A or MCP connection after the grant.
- No payment, no marketplace, no payload relay.

### Conformance (in `afdns-spec` and `afdns-mcp`)

- JSON Schema validation for manifest, memo, and grant.
- State-machine tests for memo and grant.
- Negative security cases: wrong audience, replay, revoked key, expired grant.
- A compatibility matrix against the spec version.

## 3. Build order

Build by dependency, not by repository:

| # | Step | Status |
|---|---|---|
| 1 | Canonical JSON, signing, and JWKS | Implemented in `impl/` |
| 2 | Manifest schema and validation | Implemented in `impl/` |
| 3 | Discovery index and resolve | Implemented in `impl/` |
| 4 | Dev registry, which runs steps 1–3 locally | Implemented in `impl/` |
| 5 | Memo state machine and auto-approval | Memo state machine implemented; entitlement policy storage is minimal |
| 6 | Grant issuance and local verification | Implemented in `impl/` |
| 7 | Revocation list and propagation | Implemented in `impl/` |
| 8 | MCP adapter | Implemented in `impl/` |
| 9 | Conformance suite, written alongside steps 1–7 | 98 tests in `impl/tests/` |
| 10 | Two-org pilot | Local two-org demo exists; no external pilot |
| 11 | Operated root: HSM, admission, delisting, audit, edge signers | Not implemented |

No phase starts before the object it consumes can be verified. Grant issuance
before revocation is a security hole, because a grant that cannot be withdrawn
is a permanent permission.

## 4. Target developer experience

The target split is two packages. The current reference implementation runs
from `impl/` as one package; see [`../impl/README.md`](../impl/README.md) for
the install and command set. The intended packaged experience is:

```bash
pip install afdns-mcp afdns-dev-registry
afdns dev init
afdns dev registry --port 8080
afdns dev seed examples/two-orgs
afdns dev agent --manifest examples/bank-a/dispute.json
```

Then, from an MCP host:

1. `search_agents("dispute")`
2. `resolve_agent(...)`
3. `request_connection(...)`
4. approve the memo in the seller console
5. receive a grant
6. connect to the seller's A2A or MCP endpoint
7. revoke and observe the revocation list

The quickstart should work without NPCI, without a payment rail, and without a
cloud account.

### Use cases

- **Local development:** try the protocol with two synthetic organizations.
- **Private enterprise registry:** run `afdns-dev-registry` behind the
  company's identity system; use the MCP server for internal agents.
- **DAWN demonstration:** show a discovery record, delegation, and a signed
  manifest resolving to an agent.
- **Agent framework integration:** call afDNS from an MCP host or an A2A agent
  without changing the runtime protocol.

### What a user sees

A README with:

- a one-paragraph explanation of the control plane;
- a two-minute local demo;
- a manifest example;
- a memo and grant walkthrough;
- the security boundary (“no payloads, no payments, not load-tested”);
- links to the spec and the decision records.

A `docker compose up` that starts the local registry, two organizations, and
three agents. No paid API, no model key, no external service.

## 5. Specification process

### 5.1 What “the spec” means here

The spec is the normative contract in [`../spec/`](../spec/): objects, fields,
state machines, crypto rules, TTLs, errors, and bindings. It is not the code and
not the operated root.

| Layer | What it is | Owner |
|---|---|---|
| Spec | The contract: fields, states, crypto, errors | Open, Apache-2.0 |
| MCP server and client | One implementation of the contract | Open |
| Dev registry | A local, single-node implementation | Open |
| Operated root | A deployment plus admission, keys, and policy | NPCI, closed operation |

Conformance is testable. A seller implementing the spec must accept a grant
from any conforming root, and a root must accept a manifest from any conforming
organization. Anything that cannot be tested does not belong in normative text.

### 5.2 Who reviews it

| Reviewer | What they check | What they catch |
|---|---|---|
| Protocol or API engineer | Field shapes, states, idempotency, error codes | Ambiguity two implementations read differently |
| Security architect or cryptographer | Canonicalization, JWS, DPoP, replay, key custody | Attacks the happy path hides |
| Identity engineer (bank, NPCI) | Admission, namespace, key registration | Onboarding assumptions that fail at a real institution |
| Agent platform engineer (A2A, MCP, ARD) | Manifest fields, protocol mappings | Metadata that does not match how agents register |
| SRE | TTLs, caching, failure modes, degraded mode | A design that assumes the root is always up |
| Privacy and legal | Metadata graph, retention, `user_ref`, DPDP | Minimization problems before code exists |
| Auditor or compliance | Audit events, dispute evidence, retention | Records that cannot answer the question they exist for |
| IETF or DAWN reviewer | Scope, terminology, interoperability | A submission outside the charter |
| Pilot buyer and seller engineers | End-to-end flow | The gap between a clean spec and a messy identity system |

The two highest-value reviews are the cryptographer and the pilot engineer. One
finds the flaw in the design; the other finds the flaw in the assumptions.

### 5.3 Process

1. **Decision record first.** Write why this shape, what was rejected, and what
   it costs. `docs/explanations/` is the record.
2. **Draft the normative section.** Object, operations, states, errors, security.
   Use RFC 2119/8174 terms.
3. **Change the schema and examples in the same commit.** Prose and JSON drift
   apart otherwise.
4. **Build a reference client.** A spec is not real until something runs it.
5. **Turn every MUST into a conformance test.** The suite is the executable
   spec.
6. **Run two independent implementations.** One implementation hides ambiguity;
   two expose it.
7. **Security review and threat-model pass.** Replay, audience confusion, key
   compromise, stale revocation, metadata leakage.
8. **Freeze a version.** Semver, changelog, deprecation window, errata process.
9. **Interop before adoption claims.** A running pilot beats a polished PDF.

Steps 3–5 repeat for every section. A section that has prose but no schema, no
example, and no test is a draft, not a freeze candidate.

### 5.4 Normative section template

Every section follows the same skeleton, so reviewers know where to look.

```markdown
# <Object or Operation>
Status: Draft | Normative · Version

## 1. Scope
What this section defines and what it does not.

## 2. Conventions
RFC 2119 terms; any local terms.

## 3. Object
Field table: name, type, required, constraints, meaning.
One complete JSON example.

## 4. Operations
Who may call, inputs, outputs, ordering, idempotency.

## 5. State or lifecycle
States, legal transitions, who may trigger each.

## 6. Freshness and caching
TTL, ETag or digest, revalidation, negative caching.

## 7. Errors
Condition, stable code, HTTP status.

## 8. Security considerations
Threats this section must withstand and the residual risk.

## 9. Test vectors
At least one positive and one negative case per MUST.
```

The discovery record in [`../spec/discovery.md`](../spec/discovery.md) is the
worked example of this shape.

## 6. Change control and release

- Semantic versioning: `MAJOR.MINOR.PATCH`.
- Additive fields are minor versions; readers MUST ignore unknown fields.
- A breaking change to manifest, memo, or grant requires a major version and a
  migration note.
- Deprecated fields remain for at least twelve months.
- Errata fix prose that contradicts a test; they do not change behavior.
- Implementations publish a compatibility matrix against the spec version; the
  matrix lives in `afdns-spec/conformance/`.
- The spec and the implementations release independently. The spec does not
  follow the MCP server's or the dev registry's cadence.
- Releases are signed, with an SBOM and pinned dependencies.

Admission, delisting, and retention policy are governed separately in
[`governance.md`](governance.md). The root operator may not change them without
a public change note and a review window.

## 7. License, sign-off, and security

- Apache-2.0 for code, schemas, and repository documentation.
- DCO, not a CLA. Sign off commits with `git commit -s`.
- A separate trademark policy for the afDNS name and logo.
- `SECURITY.md` in every repository.
- No contributor may claim DAWN adoption or production scale on behalf of the
  project.

## 8. Open decisions

Cross-cutting open decisions are tracked in [`prd.md`](prd.md) §9. Documents
reference that table instead of keeping their own copy; submission-specific
questions stay in their own documents.
