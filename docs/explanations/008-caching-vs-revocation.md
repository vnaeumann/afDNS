# 008 — Caching Content, Not Authority

## Decision

Cache manifests, search results, and pointers with explicit TTLs. Never cache
grants. Keep the revocation list short-lived and signed.

## Context

Caching is necessary for discovery to scale. Revocation is necessary for
authorization to be safe. They pull in opposite directions: a cached manifest is
stale metadata, a cached grant is a security hole, and a cached revocation list
is an authorization bypass.

## TTL model

| Object | Cache | TTL | Reason |
|---|---|---|---|
| Immutable manifest | Edge/CDN | 5–60 min | Content-addressed; a new version is a new digest |
| Name-to-digest pointer | Edge/client | 60 s | Mutable; a stale pointer can hide a revocation |
| Search result | Edge | 30–60 s | Mutable index; short enough to refresh |
| Revocation list | Edge/client | 15–30 s | Security-critical; must refresh |
| Grant | None | `no-store` | Bearer-like capability; never cache |
| Memo state | None | Server-side | Changes on consent; not a cache object |

## Why this choice

- A manifest is immutable by digest. Caching it is safe as long as the pointer
  to the digest is fresh.
- A search result is a convenience. A stale result is corrected on resolve.
- A revocation list is authority. It must be short-lived, signed, and
  revalidated before a high-risk connection.
- A grant is a credential. Caching it in a shared cache, a log, or a browser is
  a leak.

## Trade-offs

- Short pointer and revocation TTLs increase origin load. That is the price of
  freshness.
- A client that ignores TTL can still use stale metadata. The protocol can
  require revalidation, but it cannot enforce a bad client.
- A seller that refreshes the revocation list every 30 seconds pays a small
  cost; a seller that refreshes hourly accepts a longer window.
- `stale-while-revalidate` improves latency but widens the stale window.

## When to revisit

If push invalidation becomes reliable, pointer and revocation TTLs can grow. If
a regulator requires a specific revocation window, make it a documented
configuration, not a hidden default.
