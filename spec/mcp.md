# MCP Binding — Tool Catalog

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Transport | Streamable HTTP, stateless |
| Related | `protocol.md`, `discovery.md`, `memo.md`, `grant.md` |

## 1. Server

- Endpoint: `https://{root}/mcp`.
- Transport: Streamable HTTP. No `initialize` handshake, no `Mcp-Session-Id`.
- Every request carries `_meta` with `io.modelcontextprotocol/protocolVersion`,
  `clientInfo`, and `clientCapabilities`.
- Auth: OAuth 2.1 bearer token or mTLS; scopes in `protocol.md`.
- The server is a control plane. It never proxies a seller's tools or payloads.

## 2. Tools

| Tool | Side effect | Cacheable | Annotation |
|---|---|---|---|
| `search_agents` | None | Yes | `readOnlyHint: true` |
| `resolve_agent` | None | Yes | `readOnlyHint: true` |
| `request_connection` | Creates memo | No | `destructiveHint: false` |
| `get_memo` | None | No | `readOnlyHint: true` |
| `list_memos` | None | No | `readOnlyHint: true` |
| `respond_to_memo` | Accept/deny/counter | No | `destructiveHint: false` |
| `cancel_memo` | Cancels memo | No | `destructiveHint: true` |
| `issue_grant` | Issues credential | No | `idempotentHint: true` |
| `verify_grant` | None | No | `readOnlyHint: true` |
| `revoke_grant` | Revokes credential | No | `destructiveHint: true` |
| `report_connection` | Audit event | No | `idempotentHint: true`, `destructiveHint: false` |

Tool annotations are hints. A client MUST NOT treat them as enforcement.

## 3. `search_agents`

Input: `query`, `capability`, `protocol`, `service_type`, `org_id`,
`max_price_uap`, `cursor`, `limit`.

Output: `items`, `next_cursor`, `has_more`, `index_version`; each item carries
`agent_ref`, `digest`, `protocols`, `price`, `ttl_ms`.

`ttlMs` and `cacheScope` are set. Results are deterministic for the same query
and index version.

## 4. `resolve_agent`

Input: `agent_ref`, optional `protocol`.

Output: signed `manifest` envelope, `digest`, `pointer_ttl_ms`,
`revocation_status`, `resolved_at`.

The resolver checks signature, delegation, key status, expiry, and revocation
before returning. A revoked or expired manifest is an error, not a stale
success.

## 5. `request_connection`

Input: seller organization and agent, purpose, scopes, data classes, requested
TTL, max calls, price acknowledgement, approval mode, optional callback,
`idempotency_key`.

Output: `memo_id`, `state`, `expires_at`, seller identity.

If the buyer host needs human confirmation, the tool MAY return `input_required`
with an elicitation request; the client retries with `inputResponses` and a new
JSON-RPC id.

## 6. `get_memo` / `list_memos`

`get_memo`: input `memo_id`; output the memo if the caller is the buyer, the
seller, or an authorized auditor.

`list_memos`: input `role` (`buyer` or `seller`), optional `state`, `cursor`,
`limit`; output the caller's memos.

## 7. `respond_to_memo`

Input: `memo_id`, `action` (`accept`, `deny`, `counter`), optional
`approved_ttl_seconds`, optional `counter` terms, `seller_signature`.

Output: the updated memo. A counter MUST narrow scope, TTL, or call count; an
expansion is rejected.

## 8. `cancel_memo`

Input: `memo_id`, optional `reason_code`.

Output: `{memo_id, state: "revoked"}`. The buyer or seller may cancel before a
grant is issued.

## 9. `issue_grant`

Input: `memo_id`, `cnf` (`jkt` or `x5t#S256`), optional
`requested_ttl_seconds`, `idempotency_key`.

Output: `grant_id`, `grant` (compact JWS), `claims`, `expires_at`.

Rules:

- the memo must be `accepted`;
- TTL default 3600 seconds, max 86400, never above the memo approval;
- the grant is `no-store` and never appears in a cacheable tool result;
- the buyer must be the memo's buyer.

## 10. `verify_grant`

Input: `grant`, optional `expected_audience`, optional `expected_agent_id`.

Output: `status` (`active`, `expired`, `revoked`), `claims`, the revocation list
version, and the reason when not active.

This tool is a convenience for seller agents. A seller that verifies locally
does not need it. A verifier MUST NOT treat a successful `verify_grant` call as
proof that the seller enforced the scope.

## 11. `revoke_grant`

Input: `grant_id`, optional `reason_code`, `idempotency_key`.

Output: `{grant_id, status}`. The buyer, seller, or root may revoke. Revocation
is idempotent; a repeated call returns `already_revoked`.

## 12. `report_connection`

Input: `memo_id`, `grant_id`, `outcome` (`completed`, `failed`, `cancelled`),
optional `receipt_digest`, optional `error_code`.

Output: `{event_id, recorded_at}`. The event is append-only. A receipt digest is
a SHA-256 over the parties' agreed receipt; the payload is not uploaded.

## 13. Cache rules

Cache TTLs and scopes are defined once in [`protocol.md`](protocol.md) §8.
`search_agents` is cacheable; `resolve_agent` is private and short-lived; memos,
grants, and revocations are never cached. A tool result that contains a grant
MUST NOT carry `ttlMs`.

## 14. Errors

Protocol errors use JSON-RPC:

- malformed request: `-32600` / `-32602`;
- unknown tool: `-32602`;
- unsupported MCP protocol version: `-32022` with the supported versions.

Domain errors use `isError: true` with a stable `code` from `errors.md`. A
domain error is actionable; it does not leak a token, a signature, or a stack
trace.

## 15. Statelessness

The server does not infer state from a connection. Every request carries its
protocol version and capabilities. A memo or grant is referenced by an explicit
ID, never by a transport session.
