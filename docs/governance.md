# Governance — afDNS

| Field | Value |
|---|---|
| Document | Governance and operations |
| Version | 0.1.0-draft |
| Date | 2026-11-20 |
| Status | Draft; NPCI is the initial operator |
| Related | `prd.md`, `architecture.md`, `threat-model.md` |

## 1. Scope

This document covers the rules for operating the afDNS root registry, not the
rules for the agents that organizations publish. Organizations remain
responsible for their own agents, endpoints, data, and sessions.

afDNS is initially operated by NPCI. The long-term intention is to move root
custody and policy to an independent body, with NPCI continuing as an operator
or participant. No date is claimed.

## 2. Roles

| Role | Responsibility |
|---|---|
| **Root operator** | Runs the registry, keys, admission, delisting, and audit infrastructure |
| **Organization administrator** | Controls the organization's namespace, keys, agents, and memo approvals |
| **Agent owner** | Publishes and maintains a manifest and endpoint |
| **Buyer** | Requests connections and presents grants |
| **Seller** | Accepts or denies memos and verifies grants |
| **Auditor** | Queries authorization events; does not see payloads |
| **Appeal panel** | Reviews delisting and key-revocation disputes |

## 3. Admission

Initial participation is invite-only. An organization is admitted when it
provides:

1. a legal identity and a responsible contact;
2. a namespace claim: a delegated name under the afDNS namespace or a
   verifiable DNS domain;
3. an organization signing key or key reference;
4. a security contact and an incident process;
5. acceptance of the acceptable-use policy and audit terms.

The root operator verifies namespace control before delegation. The root
operator does not certify the quality or safety of the organization's agents.

Admission is recorded as a signed delegation. Delegation is scoped: the
organization can publish agents under its delegated namespace, not under
another organization's namespace.

## 4. Delisting

The root operator may delist an organization for:

- a security incident or a compromised key that the organization does not
  contain;
- repeated policy violations, fraud, or illegal activity;
- failure to maintain a valid contact or key;
- a court or regulator order.

Delisting:

1. removes the organization's delegation and index entries;
2. revokes outstanding grants and marks the organization's keys untrusted;
3. leaves the organization's own agents running on its infrastructure, but
   unreachable through afDNS;
4. preserves audit records and the delisting decision.

Delisting is not deletion. The audit record must let an authorized reviewer
reconstruct what happened.

## 5. Appeals

An organization may appeal a delisting or key revocation. The appeal panel
reviews:

- the evidence for delisting;
- the organization's remediation;
- the impact on third parties.

The panel may uphold, narrow, or reverse the decision. The root operator
publishes the outcome and the reason category, not the confidential evidence.
The appeal process is deliberately light in v0.1; it becomes a formal
multi-stakeholder process when the root moves to an independent body.

## 6. Root key custody

For the initial deployment, NPCI holds the root signing key.

Requirements:

- HSM or managed KMS, not a file on a server;
- threshold signing for the root key when the operation supports it;
- documented rotation and emergency revocation;
- a signed, append-only transparency log of delegations, delistings, and key
  changes;
- separated duties between the person who approves a delegation and the person
  who operates the HSM.

The long-term target is a separate root authority with a quorum of member
organizations. The protocol does not depend on who holds the key; the trust
anchor does.

## 7. Change process

Spec versioning, deprecation, and release follow
[`development.md`](development.md) §6.

The root operator may not change admission, delisting, or retention policy
without a public change note and a review window.

## 8. Data governance

### 8.1 What the root stores

- organization and agent identifiers;
- manifests, pointers, and digests;
- memo terms and decisions;
- grant metadata and revocation state;
- authorization events and receipt hashes;
- `user_ref`, a pseudonymous reference, when supplied.

The root does not store payloads, attachments, model context, or raw user IDs in
the shared deployment.

### 8.2 Retention

| Data | Hot retention | Long-term |
|---|---|---|
| Memo and audit events | 90 days | Essential event record |
| Grant metadata | 90 days | Essential event record |
| Manifests and pointers | Current + prior digest | Digest history |
| Revocation records | Current | Permanent |
| Raw user IDs | Tenant only | Tenant policy |

“Essential event record” means: `event_id`, timestamp, memo/grant IDs, buyer and
seller org IDs, agent ID, `user_ref`, action, decision, policy version, reason
code. It does not include payloads or free-text business content.

### 8.3 DPDP roles

In the shared deployment, the root operator is a data fiduciary for the
authorization metadata it collects, or a processor where the organization
directs the processing. In a private deployment, the enterprise is the
fiduciary and afDNS is a processor. The contract must state which role applies.

Purpose limitation: security audit, dispute resolution, and usage accounting.
No secondary use without a new notice and a lawful basis.

### 8.4 Access

- Audit access is role-based and logged.
- Support staff see metadata only, not payloads.
- Exports are minimized and watermarked.
- A data-subject request is routed to the organization that holds the raw
  identity mapping.

## 9. Service levels

Three commitments are often conflated; keep them separate.

- **Root service level.** The operator's measured commitment for resolve and
  grant issuance availability, latency, revocation propagation, and support.
  The draft claims none of these. Publish them only after a pilot measures them.
- **Agent service level.** The manifest's `sla` object is a self-declared
  claim: availability, response time, support hours, notes. afDNS does not
  enforce it; a buyer that needs proof requires a separate attestation.
- **Commercial service level.** Contract terms, credits, and remedies between
  the two organizations. afDNS is not a party.

The protocol carries claims, the operator publishes measured commitments, and
the contract carries remedies.

## 10. Commercial model

The initial model is a small operator fee from large participants, similar in
spirit to registry fees rather than a per-query toll. No fee is charged in the
protocol. Payment for agent services is out of scope and uses a separate rail.

The root operator must not use its position to rank its own agents or to sell
sponsored placement without disclosure. If a marketplace is added later, keep
the neutral registry and the commercial marketplace structurally separate.

## 11. Liability

- A leak from the root infrastructure is the root operator's responsibility.
- A leak or failure at an organization's agent, endpoint, or session is that
  organization's responsibility.
- afDNS does not guarantee seller behavior, model output, or service quality.
- Disputes rely on the memo, grant, and signed receipt hashes. The root operator
  can provide the authorization record; it cannot adjudicate payload quality.

## 12. DAWN and IETF

afDNS may submit an individual Internet-Draft to DAWN covering discovery and
delegation. DAWN's charter is narrower than the full afDNS system: it excludes
registration, identity management, search ranking, and commerce. The draft must
not claim working-group adoption or that IETF operates afDNS.

The root operator and the open-source repositories remain separate from the
IETF process. IETF standardizes the protocol; NPCI operates the deployment.

## 13. Open decisions

The register is [`prd.md`](prd.md) §9. Governance-relevant rows:

- OQ-02 — long-term root governance;
- OQ-04 — root key custody;
- OQ-07 — production retention schedule;
- OQ-11 — appeal panel composition;
- OQ-12 — fee schedule;
- OQ-13 — root transparency log format.
