# 018 — How Agentic Services Are Packaged and Sold

## Decision

afDNS packages the **control surface** of an agent service: manifest, consent,
grant, and audit. The commercial contract, billing, payment, and dispute process
remain outside the protocol. An API key is one credential mechanism, not the
package.

## Context

“Selling an agent” can mean several different things:

- selling API access to a deterministic tool;
- selling a hosted agent that uses the seller's LLM;
- selling a workflow that runs on the buyer's model;
- selling a subscription to a capability;
- selling an outcome, such as a resolved dispute.

These have different credentials, metering, and liability. A single “API key”
model does not cover them.

## The package

| Layer | What it contains | Owned by |
|---|---|---|
| **Manifest** | Agent identity, capabilities, protocols, endpoint, model policy, price, data classes | Seller |
| **Commercial wrapper** | Contract, SLA, support, data-processing terms, price | Seller and buyer |
| **Consent** | Memo with purpose, scopes, data classes, TTL, call cap, price acknowledgement | Both parties, recorded by afDNS |
| **Runtime credential** | Session grant (or API key for a legacy adapter) | afDNS root |
| **Metering** | Calls, tokens, duration, outcomes | Local gateway or seller receipt |
| **Receipt** | Signed outcome record; hash stored for audit | Seller and buyer |
| **Settlement** | Payment, refund, GST, chargeback | Payment provider, later |

## Credential models

| Model | Identity | Scope | Revocation | Fit |
|---|---|---|---|---|
| **API key** | App | Coarse | Rotate | Legacy seller |
| **OAuth client credentials** | App | Scoped | Central | Standard API |
| **Signed grant** | Org + agent | Per seller/agent/scope | List + short TTL | afDNS default |
| **mTLS certificate** | Org/service | Strong | CRL/OCSP | High-assurance |

The afDNS grant is the default because it carries the memo, audience, and
proof-of-possession. The seller may exchange it for its own local token. It must
not pass the grant through to an upstream API.

## Pricing models (UAP placeholder)

| Model | Unit | Metering | Example |
|---|---|---|---|
| **Per call** | One request | Call count | A lookup or classification |
| **Per session** | One connection | Session count | A short interactive agent |
| **Per outcome** | One accepted result | Receipt + verification | A resolved dispute |
| **Subscription** | Period | Entitlement + usage cap | A monthly agent service |

`UAP` is a placeholder. It has no currency or legal meaning. Payment is out of
scope.

## BYOM and LLMs

| Pattern | Where the model runs | What the seller exposes | Data flow |
|---|---|---|---|
| **Seller-hosted agent** | Seller | A2A task or MCP tool | Buyer data goes to the seller |
| **Seller-hosted tools, buyer LLM** | Buyer | MCP tools or prompts | Seller sees tool calls, not model context |
| **Hybrid** | Both | Workflow + model endpoint | Contract-heavy; explicit |

The manifest declares `execution` and `model_policy`. A buyer that wants its own
LLM should prefer the second pattern: the seller exposes deterministic tools and
the buyer orchestrates with its own model. That keeps the model context at the
buyer and makes the seller's scope easier to bound.

## Measurement

| Layer | Metrics | Source |
|---|---|---|
| Usage | Calls, tokens in/out, latency, errors, cache hits | Local gateway or seller |
| Commercial | UAP units, budget consumed, subscription period | Memo + receipt |
| Quality | Eval score, human escalation, dispute rate | Attested receipt |
| Trust | Org verification, key status, incident history | Root registry |

The root sees grants and memos; the local gateway or seller sees usage events.
Neither sees payloads. For BYOM, the buyer measures the model; the seller
measures tool calls.

## Trade-offs

- The commercial contract is still bilateral. afDNS does not remove
  procurement, DPAs, or vendor risk review.
- A marketplace needs demand, trust, and dispute handling; a manifest and a
  grant are not enough.
- Per-outcome pricing needs a verifiable receipt. Without it, the buyer and
  seller disagree about what was delivered.
- API-key sellers need an adapter; the protocol does not force them to change
  overnight.

## When to revisit

When a payment provider and a settlement model exist. Keep the payment rail
behind an adapter; do not let it reshape the manifest or the memo. If a
marketplace is added, keep ranking and sponsored placement separate from the
neutral registry.
