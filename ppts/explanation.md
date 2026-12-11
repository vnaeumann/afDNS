# afDNS Deck — Presentation Notes

**Deck:** `afdns-deck.html`
**Length:** 11 slides, about 17–19 minutes
**Audience:** NPCI stakeholders, bank/partner architects, standards reviewers
**Purpose:** agree on the control-plane boundary and the next artifact, not to sell a finished marketplace.

**Status (2026-12-11):** the reference implementation now exists in
[`../impl/`](../impl/). Phase 01 (spec), 02 (MCP control plane), and 03 (dev
registry) are implemented; phase 04 has the conformance tests but no external
pilot; phase 05 (operated root and DAWN) is not implemented. This deck still
describes the plan, and its HTML, PPTX, and PDF were not regenerated.

## How to run it

- Open `afdns-deck.html` in a browser.
- Arrow keys, space, Page Up/Down, Home/End, swipe, or wheel navigate.
- `E` toggles inline editing. `Ctrl+S` downloads the edited deck.
- Fixed 1920×1080 stage scaled to the window; it stays 16:9, designed for laptop or projector.

## The argument in one sentence

afDNS is a neutral control plane for agent discovery, consent, and short-lived connection grants; it is not a message relay, a payment system, or a marketplace.

## Slide 1 — Cover (about 1 minute)

“afDNS is a root registry for agent connections. It does not run agents, carry payloads, or hold funds. It answers three questions: which agent, under what terms, and who authorized the connection.”

Set the boundary: “The name is DNS-like because of delegation and caching, not because this replaces DNS. The namespace decision is still open. What is settled is the control-plane role.”

Do not say: “This replaces DNS,” “the DNS of agents,” or “this is a marketplace.”

## Slide 2 — The gap (about 2 minutes)

“A2A cards and DNS records solve discovery. They tell you an agent exists and where it lives. They do not give you a common consent record, a short-lived credential, or an audit trail across organizations.”

Walk the three failures:

1. Directories go stale. Endpoint rotation and withdrawal leave partner views wrong.
2. Access is bespoke. Every pair negotiates its own schema, credential, and error path.
3. Consent is invisible. Nobody can prove who asked, who approved, and what was authorized.

“With N organizations and M agents, you get N×M integration work. The missing layer is not another agent runtime. It is a common manifest, a memo, and a grant.”

Pause here. If the audience does not accept that consent and audit are separate from discovery, the architecture looks like extra plumbing.

## Slide 3 — Architecture (about 2 minutes)

Trace the diagram left to right; do not read every box.

1. “The buyer searches and resolves through the edge cache and the manifest index.”
2. “The manifest is signed by the seller and addressed by digest. afDNS stores the pointer and normalized metadata, not an unsigned copy.”
3. “The buyer creates a memo. The seller accepts, denies, or counters. That is the consent record.”
4. “Only after acceptance does the grant service issue a credential. It is bound to one seller, one agent, one scope, and a short expiry.”
5. “The buyer connects directly to the seller over A2A, MCP, or HTTP. The long line at the bottom is the product boundary: afDNS never carries the payload.”
6. “Revocation and audit are control-plane events. Root keys sign delegations, grants, and revocation lists.”

The line to repeat: “Solid lines are control. The bottom line is the data plane. afDNS is not on it.”

If asked why the root sees the connection graph: “Because it authorizes the connection. That is the trust trade-off; it is why the root must stay neutral and why payloads stay out.”

## Slide 4 — Inside the control plane (about 1.5 minutes)

This is the draw.io page “2 Control-plane components.” It is the component inventory, not the request flow.

- **Admission and keys:** root operator, admin API, organization registry, key registry/JWKS, HSM/KMS.
- **Discovery and consent:** manifest index, resolver/read API, edge cache, memo service, policy store, entitlement store.
- **Grants and revocation:** grant service, revocation service, edge signer, audit log, transparency log.
- **Boundary:** the data plane never enters this box. The admin API and root keys are isolated from the public control-plane API.

Say: “The control plane is decomposed so each security decision has one owner. The root does not do everything; it delegates keys, policy, and signing.”

## Slide 5 — Publish and resolve (about 1.5 minutes)

This is the draw.io sequence, page “3 Publish and resolve.”

“Publishing is not a file upload. The admin API verifies the organization, its delegation, the key, the signature, and the digest. The index stores a pointer, not an unsigned copy. The edge pointer is invalidated. A buyer searches, gets a cached result for 30 seconds, then resolves a fresh pointer for 60 seconds. The result includes the signed manifest, freshness, and revocation state.”

Point to the two TTLs: **30 seconds for search, 60 seconds for the pointer.** “The manifest itself is immutable by digest; the pointer is the mutable part.”

## Slide 6 — Consent becomes a credential (about 2 minutes)

This is the draw.io sequence, page “4 Memo, grant, connect.”

“The buyer does not get a token by asking. It asks for a connection: purpose, scopes, data classes, TTL, call cap, price acknowledgement. The memo service records the request, signed by the buyer. The seller accepts, denies, or counters. A counter can only narrow scope, TTL, or calls.”

“Only after acceptance does the grant service issue a JWT. It is bound to the seller, the agent, the scope, the memo, a `jti`, and proof-of-possession. The seller verifies locally against JWKS and the revocation list. The grant is `no-store`.”

“Then the buyer connects directly. The grant authorizes; it does not carry the session.”

## Slide 7 — The contract (about 2 minutes)

This is the metadata model.

**Manifest:** organization-signed, immutable, content-addressed. Holds identity, capabilities, protocols, model policy, price in UAP, and freshness. The digest is the version; a version string is only a label.

**Memo:** buyer and seller signed. Holds purpose, scopes, data classes, TTL, call cap, price acknowledgement. A counter can only narrow. Human approval for a new pair; auto-approval for a pre-approved repeat, with the memo still recorded.

**Grant:** root-signed, short-lived. One seller, one agent, one scope. Default one hour, maximum 24 hours with approval. Carries `memo_id`, `jti`, and `cnf` for DPoP or mTLS. The seller verifies locally.

“The grant is a permission slip, not a session.”

On UAP: “A placeholder unit of account. No payment rail, wallet, or settlement in this design.”

## Slide 8 — Revocation and delisting (about 1.5 minutes)

This is the draw.io sequence, page “5 Revoke and delist.”

“Revocation is a signed list with a version and a 30-second TTL. A seller refreshes it and rejects the grant locally. Revocation covers a grant, a key, an agent, or a whole organization.”

“Delisting removes delegation and index entries and revokes outstanding grants. The organization's agents keep running on its own infrastructure, but are unreachable through afDNS. Audit records survive. The organization can appeal.”

“The root can delist an organization; the organization controls its agents.”

## Slide 9 — Deployment and trust (about 1.5 minutes)

This is the draw.io page “6 Deployment and trust.”

- Edge tier: anycast/CDN, edge cache, delegated edge signer, signed revocation list, API gateway/WAF.
- Regional write leader and read replica: writes and grant signing are consensus-bound; reads cache.
- Root trust zone: HSM/KMS, isolated admin API, root key custody, transparency log.
- Organizations and tenants: direct data plane, tenant private registry with raw user IDs, audit cold storage.

Say: “The root authorizes, but it does not carry the payload. Reads cache; grants and writes need consensus. Root keys never leave the root trust zone.”

## Slide 10 — Build timeline (about 1.5 minutes)

This is a sequence, not a schedule. Say that explicitly; there are no weeks or dates.

1. **Spec.** Manifest, memo, grant, revocation, OpenAPI, JSON Schemas. For a reviewable, testable protocol.
2. **MCP control plane.** Server tools and Python client: search, resolve, memo, grant, verify, revoke. For any MCP host to use afDNS without custom glue.
3. **Dev registry.** Single-node SQLite, `.test` namespace, two organizations, three agents. For a local demo and private enterprise deployment.
4. **Conformance + pilot.** Schema, state, security, and failure tests; a two-org pilot. For proof that consent and revocation work, not a scale claim.
5. **Root + DAWN.** HSM, admission, delisting, audit, regional signers; discovery/delegation draft. For a production trust anchor and standards review.

Close with the quote: “Spec before code. Local before central. Proof before production.”

If asked “when,” say: “The sequence is the commitment; the calendar is not. Each stage gates the next.”

## Slide 11 — What survives (about 2 minutes)

This is the pressure-test slide. Do not rush it.

**Build order:** spec, schemas, OpenAPI; MCP server and Python client; local single-node registry; conformance tests and two-org examples.

**Not claimed:** no message relay or payload inspection; no payments, wallets, or settlement; no quality guarantee; no load or production-scale evidence; no DAWN adoption.

Close: “A root registry is a trust anchor, not a runtime. If it stops being neutral, it stops being useful.”

Ask: “The next decision is not ‘build the marketplace.’ It is ‘approve the spec and the MCP control plane, then test it with two organizations.’”

## Pressure test: claims that survive and claims that do not

### Keep

- afDNS is a control plane, not a message relay.
- The data plane is direct A2A/MCP/HTTP.
- The protocol records manifest, memo, grant, revocation, audit.
- The manifest is signed and content-addressed.
- The memo is consent, not a payload.
- The grant is audience-bound, short-lived, proof-of-possession.
- The root can delist an organization; the organization controls its agents.
- The spec and MCP server are open by design; the root is operated.
- Payments and marketplace ranking are out of scope for this artifact.

### Qualify

- “DNS-like” means delegation, signed data, anycast, and caching. It does not mean DNS's per-query model, and it does not mean a final namespace.
- “Open source” means spec, schemas, MCP server/client, and dev registry are planned under Apache-2.0. The root registry, keys, admission, and delisting policy stay operated.
- “NPCI” means initial operator, not permanent governance.
- “DAWN” means a provisional discovery/delegation profile, not an adopted standard.
- “User-level audit” means `user_ref` at the shared root; raw user IDs stay with the organization.

### Drop

- “afDNS replaces DNS.” It does not.
- “One protocol for all agents.” It standardizes metadata and consent, not payloads.
- “Agent marketplace.” No demand evidence, payment rail, ranking, or dispute process yet.
- “Internet scale.” No load tests.
- “Secure by default.” The spec defines requirements; no implementation has been audited.
- “No central authority.” afDNS is a root registry. It is central by design.
- “DAWN will adopt this.” A draft is a proposal.

## Questions the audience will ask

**“Isn't this just DNS?”** No. DNS resolves a name to an address. afDNS resolves an agent to a signed manifest, records consent, and issues a grant. The analogy applies to delegation and caching, not authorization.

**“Isn't this an API gateway?”** An API gateway enforces route access inside one trust domain. afDNS is cross-organization discovery, consent, and audit. It authorizes a direct connection; it does not proxy it.

**“Why would a bank use this instead of a bilateral API?”** For two parties and one API, it probably would not. It pays off when many organizations, agents, and protocols create N×M integration work, or when the auditor needs a common who-to-whom record.

**“MCP or A2A?”** Both. The manifest points at the protocol the seller exposes. MCP is host-to-tool; A2A is agent-to-agent. afDNS does not translate between them.

**“Why not x402 now?”** x402 is a payment-rail choice, not a discovery or consent primitive. Indian banks operate under UPI and regulated rails; a stablecoin-oriented rail is not the default. Keep the payment adapter separate. UAP is a placeholder.

**“What if the root is compromised?”** HSM/KMS, rotation, short grant TTLs, revocation, audit, and eventually threshold signing and an independent operator. A compromised root can forge delegations and grants; that is the residual risk. Do not claim otherwise.

**“How does it scale?”** Reads cache at the edge. Grants use cached per-pair policy and delegated edge signers; the root should not do a database write per connection. No load test has been run, so no throughput claim is made.

**“What about privacy?”** No payloads. The root sees metadata, memo terms, and authorization events, including the connection graph. `user_ref` is pseudonymous; raw user IDs stay in the tenant. A DPIA and retention schedule are required before real data.

**“Is this open source?”** The spec, schemas, MCP server/client, and local registry are planned under Apache-2.0. The operated root, its keys, admission, and delisting policy are not open source. The trust anchor, not the code, is the moat.

**“Why eleven slides?”** This is a decision deck, not the spec. The spec and 18 decision records carry the detail.

## What to ask for

1. **Decision:** approve the spec + MCP control-plane prototype for two synthetic organizations. No payments, no marketplace.
2. **Critique:** is the control-plane boundary right, or should the root also carry metadata deltas / relay payloads? If relay, the privacy, latency, and regulatory scope change.
3. **Pilot:** name one internal or partner use case where discovery + consent + audit is worth more than a bilateral API.

## Delivery notes

- Do not read the slides. Point at the diagram and talk.
- Pause after slide 2 and slide 11; those are the argument.
- If the room is conservative, spend less time on “marketplace” and more on audit, delisting, and revocation.
- If the room is standards-focused, lead with the DAWN profile and say clearly that grants are a separate draft.
- If asked for numbers: “not load-tested; here is the test plan,” not a fabricated throughput figure.
- The draw.io sequences are pages 3, 4, and 5 of `diagrams/afdns-floorplan.drawio`; the architecture plate is derived from `diagrams/afdns-architecture.html`.
- Slide 3 uses `assets/system-context-palette.png`; slide 9 uses `assets/deployment-trust-palette.png`.

## Files

- `afdns-deck.html` — the deck.
- `assets/system-context-palette.png` — system context plate.
- `assets/deployment-trust-palette.png` — deployment and trust plate.
- `assets/drawio-publish-blue.png` — publish and resolve sequence.
- `assets/drawio-memo-blue.png` — memo, grant, connect sequence.
- `assets/drawio-revoke-blue.png` — revocation and delisting sequence.
- `../diagrams/png/02-control-plane.png` — source for the slide 4 component map.
- `../diagrams/afdns-floorplan.drawio` — editable source for the sequences.
- `../diagrams/afdns-architecture.html` — interactive architecture diagram.
- `../diagrams/afdns-implementation.html` — reference implementation module map.
- `../impl/` — runnable reference implementation.
- `../docs/` — PRD, architecture, governance, threat model, test plan, DAWN profile.
- `../docs/explanations/` — 18 decision records and trade-offs.
