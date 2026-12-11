# 009 — Pseudonymous User References in the Shared Root

## Decision

The shared root stores `user_ref`, a pseudonymous reference. Raw user IDs stay
with the organization or in a tenant deployment. The event record still answers
who did what to whom, when, for the organization that holds the mapping.

## Context

An enterprise audit needs user-level attribution: “which employee used which
agent, and how much.” That is reasonable inside an organization. It is a
different decision for a shared inter-organizational root that serves many
organizations.

Under India's DPDP Act, a user ID that identifies a person is personal data.
Retaining it in a central registry creates purpose-limitation, notice, access,
and retention obligations that the root operator may not be positioned to
fulfill.

## Options

| Option | Audit value | Privacy | Operational cost |
|---|---|---|---|
| **Raw user ID everywhere** | Highest | Worst; central PII honeypot | Consent, access, breach scope |
| **Pseudonymous `user_ref` in root** | Good with tenant mapping | Better; root cannot identify | Mapping service per tenant |
| **No user identity** | Weak for chargeback | Best | Cannot answer “who” |

## Why this choice

- The root can still answer “organization A's user_ref 7 connected to
  organization B's dispute agent at time T.” The organization resolves user_ref
  7 to an employee.
- The central root does not need the raw identity to authorize or audit a
  connection. It needs a stable, non-reversible reference.
- The tenant deployment can keep raw IDs because the enterprise is the data
  fiduciary and already has the employment relationship.
- It preserves the user's audit requirement without turning the root into a
  directory of people.

## Trade-offs

- Cross-organization correlation requires the organizations to map their own
  user_refs. A regulator may want a single view; that requires a legal process,
  not a default field.
- A pseudonymous reference can still be personal data if it is linkable. Treat
  it as personal data, minimize it, and restrict access.
- Some audits genuinely need the raw ID at the root. If a regulator requires it,
  encrypt it, restrict it, define the purpose, and shorten retention.

## When to revisit

If a regulator or a member requires raw user IDs at the root, add an explicit,
tenant-controlled field with encryption and access control. Do not make it the
default.
