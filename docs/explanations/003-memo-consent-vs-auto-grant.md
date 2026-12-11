# 003 — Memo Always, Auto-Approve Repeats

## Decision

Every new connection creates a structured memo. A repeat pair with pre-approved
scopes may auto-approve, but the memo and the policy version are still recorded.

## Context

A grant can be issued in three ways:

1. silently, because a policy says yes;
2. after a human or agent at the seller reviews a request;
3. after an automated policy review that records the decision.

The first is fast but leaves no consent record. The second is safe but does not
scale. The third is a compromise.

## Options

| Option | Speed | Consent record | Seller control |
|---|---|---|---|
| **Silent policy grant** | Fast | Weak | Policy only |
| **Memo always, human approval** | Slow | Strong | Strong |
| **Memo always, auto for repeats** | Fast after first | Strong | Strong on first, policy on repeat |

## Why this choice

- The memo is the evidence that the buyer asked for a specific agent, purpose,
  scope, data class, duration, and price. Without it, a dispute has only a token.
- The first connection between two organizations deserves a review. It is where
  trust, data handling, and commercial terms are established.
- Repeats are predictable. A seller can pre-approve a scope for a known buyer
  and still keep the record.
- Auto-approval is a policy decision, not a hidden default. It carries an
  approver, a policy version, and an expiry.

## Trade-offs

- The first connection is slower. That is the point.
- A human approval step can become a bottleneck. Auto-approval and delegated
  approvers mitigate it.
- The memo stores commercially sensitive terms. Minimize free text, encrypt at
  rest, and keep attachments outside the root.
- A malicious seller key can sign a fake acceptance. Revocation and audit limit
  the damage.

## When to revisit

If volume makes even repeat approval impractical, expand auto-approval to more
scopes, but keep the memo. If a regulator requires explicit human consent for a
class of data, disable auto-approval for that class.
