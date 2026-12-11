# 012 — DAWN Scope: Discovery and Delegation First

## Decision

Submit an individual Internet-Draft to DAWN covering discovery and delegation.
Do not submit the memo, grant, pricing, or marketplace as part of the same
draft. Treat the submission scope as provisional.

## Context

DAWN's charter is narrow: minimum public discovery information about AI
resources; DNS and mDNS are candidates, not requirements. The charter excludes
open-ended search, ranking, identity management, registration, indexing across
the wider Internet, and anything past initial discovery.

afDNS includes discovery, but it also includes consent, grants, revocation,
audit, and a commercial layer. Most of that is outside the charter.

## Options

| Option | Reviewer reaction | Risk |
|---|---|---|
| **Submit the whole system** | “Out of charter” | Rejected as a WG item |
| **Discovery and delegation only** | Fits the charter | Less of the system is standardized |
| **No submission** | Safe | No standards path |

## Why this choice

- A draft that tries to standardize a registry, a grant format, and a
  marketplace in a discovery WG gives reviewers an easy reason to reject it.
- Discovery and delegation are the parts that benefit from Internet review:
  naming, DNS records, manifest pointers, freshness, and security.
- The memo and grant can be a separate draft or an implementation profile. If
  the community wants them, they can be proposed on their own merits.
- IETF standardizes protocols; it does not operate afDNS. The draft should not
  imply otherwise.

## Trade-offs

- The grant and memo are not standardized, so cross-vendor consent may remain
  deployment-specific.
- Two drafts take longer than one.
- DAWN may never adopt even the discovery profile. A draft is a proposal, not a
  guarantee.
- The implementation evidence still matters; a draft without running code is
  weaker.

## When to revisit

If DAWN's charter expands to authorization or consent, submit the grant profile
there. If another WG or a BoF takes up agent authorization, use that venue. Do
not reopen the charter in the first draft.
