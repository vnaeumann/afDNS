# 015 — No Payments Yet; UAP Is a Placeholder

## Decision

Do not build payments, wallets, settlement, refunds, GST, or chargebacks in the
core. Use `UAP` as a price unit in the manifest and memo, with no payment
semantics.

## Context

The commercial story includes agents buying services from other agents, with
x402 or a similar rail. That is a separate system with its own regulation,
reconciliation, fraud, and dispute handling. Building it into the control plane
would make every protocol decision depend on a payment model that is not
settled.

## Options

| Option | Speed to demo | Risk |
|---|---|---|
| **x402 now** | Fast for crypto-native buyers | Regulatory mismatch for Indian banks; per-request model is too coarse |
| **UPI/AP2 now** | Fits Indian rails | Requires a payment partner, mandates, reconciliation |
| **UAP placeholder** | Keeps the control plane neutral | Commercial story incomplete |

## Why this choice

- Payments are orthogonal to discovery and authorization. A grant can carry a
  budget cap without holding funds.
- x402 is an HTTP 402, stablecoin-oriented rail. It is a reasonable option for
  some buyers, not a default for NPCI member banks.
- Agent services are priced per call, per session, per outcome, or by
  subscription. A single per-request rail does not cover that.
- Refunds, GST, chargebacks, and dispute liability belong to the payment
  framework owner, not the registry.
- A placeholder lets the manifest and memo carry price metadata without
  committing to a rail.

## Trade-offs

- The marketplace story is incomplete until payments exist.
- `UAP` is undefined; it must not be used as a real currency or a unit with
  legal meaning.
- A seller cannot settle a transaction through afDNS.
- The root cannot meter revenue or take a transaction fee.

## When to revisit

When a payment partner, a legal model, and a reconciliation process exist. The
payment rail should plug in behind the grant/memo boundary, not reshape the
manifest or the consent flow. Keep `price` as metadata; keep settlement
external.
