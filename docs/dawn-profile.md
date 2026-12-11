# DAWN Profile — Provisional Position

| Field | Value |
|---|---|
| Document | DAWN/IETF profile and submission position |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Provisional; submission scope not final |
| Related | `../spec/protocol.md`, `governance.md`, `explanations/012-dawn-scope.md` |

## 1. Why DAWN

DAWN is the IETF working group on agent discovery. Its charter is deliberately
narrow: minimum public discovery information about AI resources; DNS and mDNS
are candidates, not requirements. The group is the natural place to align
afDNS's discovery and delegation vocabulary with the Internet.

The full afDNS system is larger than DAWN's charter. A submission should not
pretend otherwise.

## 2. What DAWN can accept

| afDNS element | DAWN fit | Position |
|---|---|---|
| Discovery record and manifest pointer | Strong | Submit as the core profile |
| Organization-to-agent delegation | Strong | Submit with the discovery profile |
| MDI alignment (entity type, reachability, protocol, services) | Strong | Reuse DAWN terminology |
| DNS-AID / ARD / MCP / A2A interoperability | Strong | Describe mappings, not a new runtime |
| Security and privacy considerations | Required | Include |
| Registry operation, admission, delisting | Weak | Deployment; not the draft |
| Memo and consent | Weak / out of charter | Separate draft or appendix |
| Grants and revocation | Weak / out of charter | Separate draft or appendix |
| Pricing, UAP, marketplace | Out of charter | Do not submit |

The charter excludes open-ended search, semantic matchmaking, ranking,
capability/intent-based selection, indexing across the wider Internet, identity
management and stable identifiers, entity registration, discovery of
discovery servers, bulk capability transfer, and schema extensibility. A draft
that claims these as DAWN work will be rejected or redirected.

## 3. Proposed draft scope

Working title: **Discovery and Delegation for Agent Connection Setup**.

The draft should specify:

1. a discovery record that points at a signed agent manifest;
2. the minimum information needed to select a connection: entity type,
   reachability, protocol, and service reference;
3. organization-to-agent delegation and the namespace or index binding;
4. signature and digest rules for the manifest pointer;
5. freshness, caching, and revocation of the discovery record;
6. security and privacy considerations;
7. mappings to DNS-AID, ARD, A2A Agent Cards, and MCP server metadata.

It should not specify:

- the root registry's admission or delisting policy;
- memo negotiation or grant token format;
- pricing, payment, or marketplace ranking;
- a new transport;
- a new global namespace before the community decides.

The draft standardizes the record, not the index. Normalization, sharding, cache
topology, and query behavior remain deployment choices. What must be
standardized is what a client can verify without trusting the index: the
record, the digest, the delegation, freshness, and revocation status.

## 4. Relationship to existing work

| Work | Relationship |
|---|---|
| DNS-AID | A bootstrap and discovery source; afDNS can index the result |
| ARD | A catalog/search model; afDNS can consume or expose an ARD catalog |
| A2A Agent Cards | A runtime metadata source; afDNS points at the card and digest |
| MCP | A host-to-tool protocol; afDNS can index an MCP server and authorize a direct connection |
| DAWN MDI | The minimum-information vocabulary to align with |
| FAMS-P / AMSP | Federation sync work; afDNS is a deployment model, not a competing wire spec |

## 5. Submission position

Recommended sequence:

1. Publish the afDNS spec and a running local implementation.
2. Submit an individual Internet-Draft for discovery and delegation.
3. Present implementation evidence and interop results at DAWN.
4. Submit the memo/grant profile separately only if there is community
   interest and a charter fit.
5. Do not claim working-group adoption, IETF operation of afDNS, or standards
   compliance before it exists.

The root registry remains an NPCI-operated deployment. IETF standardizes the
protocol; it does not run the service.

## 6. Open issues before submission

| Issue | Why it blocks a draft |
|---|---|
| Namespace | A draft cannot say “namespace TBD”; pick a model or describe both |
| Delegation record | Needs a concrete wire shape and verification rules |
| Freshness and revocation | Needs a TTL and digest rule that reviewers can test |
| DNS vs well-known | Decide whether the bootstrap is a DNS record, an HTTPS well-known document, or both |
| Security considerations | Must address poisoning, impersonation, replay, and privacy |
| Relationship to ARD | Avoid duplicating an existing catalog model |

## 7. Status

This document is provisional. The submission scope is not final. The current
recommendation is discovery and delegation first; memo and grant later, or in a
separate draft.
