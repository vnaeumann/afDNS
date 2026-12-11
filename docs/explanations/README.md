# Explanations — Decisions, Comparisons, Trade-offs

This folder records why afDNS is shaped the way it is. Each note states the
decision, the alternatives that were considered, the reason for the choice, the
trade-off accepted, and the condition that would reopen it.

These are engineering decision records, not marketing material. A decision that
looks obvious in the final design usually had a credible alternative; the note
names it.

## Index

| # | Decision | Choice | Main alternative |
|---|---|---|---|
| [001](001-control-plane-vs-data-plane.md) | Where afDNS sits | Control plane; direct data plane | Central message relay |
| [002](002-manifest-vs-universal-protocol.md) | What is standardized | One manifest and consent contract | One universal agent protocol |
| [003](003-memo-consent-vs-auto-grant.md) | How consent works | Memo always; auto-approve repeats | Silent policy grant |
| [004](004-grants-vs-api-keys.md) | Runtime credential | Short-lived, audience-bound grant | API key per consumer |
| [005](005-afdns-vs-direct-api.md) | When to use afDNS | Many orgs/agents/protocols | Bilateral API integration |
| [006](006-dns-comparison.md) | How DNS-like afDNS is | Delegation, anycast, caching | Literal DNS root model |
| [007](007-mcp-a2a-ard-http.md) | Protocol scope | Discover all, translate none | Pick one runtime protocol |
| [008](008-caching-vs-revocation.md) | Freshness model | Cache content, not authority | Uniform TTL |
| [009](009-pseudonymous-user-refs.md) | User identity in the root | `user_ref` in root; raw IDs in tenant | Raw user IDs everywhere |
| [010](010-apache-2-vs-mit.md) | License | Apache-2.0 | MIT |
| [011](011-three-repos-open-core.md) | Repository and open-source split | Three repos; open core | Monorepo; fully open root |
| [012](012-dawn-scope.md) | DAWN submission | Discovery and delegation first | Submit the whole system |
| [013](013-namespace-opaque-ids.md) | Namespace and identifiers | `.test` dev; opaque IDs | DNS names in the wire format |
| [014](014-intraorg-vs-api-gateway.md) | Internal enterprise use | Agent control plane + local gateway | API gateway only |
| [015](015-no-payments-yet.md) | Payments | Defer; UAP placeholder | x402 or a wallet now |
| [016](016-python-reference.md) | Implementation language | Python reference | Go/Rust first |
| [017](017-no-load-testing.md) | Performance evidence | Functional and security tests only | Load test now |
| [018](018-packaging-and-selling.md) | Packaging and selling | Manifest + memo + grant; API key is one option | API key as the package |

## Reading order

- **Architecture:** 001 → 002 → 007 → 006 → 008
- **Consent and credentials:** 003 → 004 → 005 → 014
- **Governance and distribution:** 009 → 010 → 011 → 012 → 013
- **Scope control:** 015 → 016 → 017 → 018

## A note on trade-offs

Every choice here accepts a cost:

- a control plane adds a dependency but avoids payload concentration;
- a manifest avoids a universal runtime but does not translate payloads;
- a memo adds a step but creates a consent record;
- a grant adds protocol surface but removes long-lived API keys;
- Apache-2.0 adds patent protection but more license text;
- three repos add release overhead but keep the spec independent;
- deferring payments keeps the core small but delays the commercial story.

If a note does not name the cost, it is incomplete.
