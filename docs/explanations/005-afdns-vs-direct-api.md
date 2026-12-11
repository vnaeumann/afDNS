# 005 — afDNS vs Direct API Integration

## Decision

afDNS is justified when many organizations, agents, or protocols create N×M
integration work. For two known parties with one API and an existing contract,
direct integration is simpler.

## Context

A bank can connect to a partner's agent by exchanging an OpenAPI document, an
API key, and a network allowlist. That works. It becomes expensive when the
number of partners and agents grows, when each partner uses a different
protocol, and when every pair invents its own consent and audit record.

## Comparison

| Dimension | Direct API | afDNS |
|---|---|---|
| Discovery | Manual; you must know the endpoint | Search by capability, org, protocol |
| Onboarding | Bilateral contract, credentials, allowlist | Manifest, memo, grant |
| Auth | Bespoke per pair | Common grant, local verification |
| Audit | Per-gateway logs | Common authorization event |
| Latency | Lowest | One setup step for a new pair |
| Dependency | None | Root registry and trust anchor |
| Governance | Bilateral | Admission and delisting policy |
| Protocol | Whatever the pair builds | A2A, MCP, ARD, HTTP in one index |
| Payload compatibility | The pair's problem | Still the pair's problem |

## Why this choice

- The value of afDNS is not “an API call.” It is the reduction of integration
  work and the creation of a consent record across organizational boundaries.
- For two parties, that record may not be worth a new dependency. For twenty
  parties and a hundred agents, it is.
- The control plane can be adopted incrementally: use it for discovery first,
  then memo and grants, then audit.
- It does not force the seller to change its runtime. That is what makes
  adoption additive.

## When direct is better

- Two organizations, one endpoint, a long-lived contract.
- The API is internal and the identity system already covers it.
- Latency is so tight that an extra setup step is unacceptable.
- The parties already have a strong audit and consent process.
- The seller cannot expose a manifest or accept a grant.

## When afDNS is better

- Many agents across teams, vendors, or protocols.
- The buyer does not know which seller exists until it searches.
- The seller needs a per-connection consent record.
- The auditor needs who-to-whom authorization across organizations.
- The root needs to delist an organization without touching its agents.

## Trade-offs

afDNS adds a trust anchor, a new dependency, and a governance surface. It does
not remove the legal contract, the data-protection review, or the payload
compatibility work. It removes repeated discovery and credential plumbing, not
procurement.

## When to revisit

If the number of participants stays small and one protocol dominates, afDNS is
overhead. Use the control plane as a private registry and keep direct API
integration for the runtime.
