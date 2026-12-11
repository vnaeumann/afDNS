# 013 — Namespace and Opaque Identifiers

## Decision

Use `org.afdns.test` for local development. Keep `org_id` and `agent_id` opaque
in the wire format. Add an optional `dns_name` field for a future production
namespace.

## Context

The production namespace is undecided: delegated names under `afdns`, or
organization-owned DNS names indexed by afDNS. The protocol should not have to
change when that decision is made.

## Options

| Option | Pros | Cons |
|---|---|---|
| **`.local`** | Familiar for local dev | Reserved for mDNS; collides with mDNS |
| **`.test`** | Reserved for testing; no collision | Not a production namespace |
| **`org.afdns`** | Simple delegation; afDNS controls | afDNS owns the name; harder to federate |
| **Org-owned DNS** | Organization controls its identity | Requires DNS verification and DNSSEC |
| **Opaque IDs** | Namespace-independent | No human-readable name in the wire format |

## Why this choice

- `.local` is not a safe placeholder; it is the mDNS special-use domain. Use
  `.test`, which is reserved for testing.
- An opaque `org_id` and `(org_id, agent_id)` pair let the namespace change
  without a protocol version bump. The display name and optional `dns_name` are
  presentation fields.
- It avoids baking a governance decision into the schema. The root can later
  choose delegation or org-owned DNS without breaking clients.
- It also avoids leaking organizational structure in IDs. The display name can
  be human-readable.

## Trade-offs

- Opaque IDs are harder to debug. Provide a display name and a resolve-by-name
  helper.
- Clients must not parse IDs for meaning; document that explicitly.
- A future DNS profile still needs a mapping from `dns_name` to `org_id`, and a
  verification rule.
- `.test` must never be used in production; the registry should reject it
  outside a development mode.

## When to revisit

Before the DAWN submission, because a draft cannot say “namespace TBD.” The
choice is between delegated names and org-owned DNS. If delegated, define
transfer, revocation, and dispute rules. If org-owned, define the DNS proof and
the fallback for organizations without a domain.
