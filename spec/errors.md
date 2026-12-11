# Errors

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Related | `protocol.md`, `discovery.md`, `memo.md`, `grant.md` |

## 1. Two error channels

| Channel | Use | Shape |
|---|---|---|
| **Protocol error** | Malformed request, unknown tool, unsupported version, auth failure | JSON-RPC error (MCP) or HTTP problem |
| **Domain error** | The request is well formed but the operation cannot complete | MCP tool result with `isError: true`; HTTP problem with a stable code |

Do not return an empty success when the work failed.

## 2. HTTP problem

```http
HTTP/1.1 409 Conflict
Content-Type: application/problem+json
```

```json
{
  "type": "https://afdns.example/problems/memo-state-invalid",
  "title": "Memo state does not allow this action",
  "status": 409,
  "code": "memo_state_invalid",
  "detail": "Memo memo_01J is accepted and cannot be countered.",
  "request_id": "req_01J...",
  "retryable": false,
  "details": {"state": "accepted", "action": "counter"}
}
```

Rules:

- `code` is stable and machine-readable.
- `detail` names the field or constraint; it never contains secrets, tokens, or
  stack traces.
- `retryable` says whether an unchanged retry can succeed.
- `request_id` is included in logs and support responses.
- `details` is optional and bounded.

## 3. Error codes

| Code | HTTP | Retryable | Meaning |
|---|---|---|---|
| `invalid_request` | 400 | No | Missing or malformed field |
| `unsupported_version` | 400 | No | Protocol or schema version not supported |
| `invalid_signature` | 400 | No | Signature or digest does not verify |
| `unauthenticated` | 401 | No | Missing or invalid token |
| `forbidden` | 403 | No | Authenticated but not allowed |
| `not_found` | 404 | No | Object does not exist or is hidden |
| `method_not_allowed` | 405 | No | Wrong HTTP method |
| `conflict` | 409 | No | State or unique constraint conflict |
| `memo_state_invalid` | 409 | No | Transition not allowed |
| `memo_expired` | 410 | No | Memo is past `expires_at` |
| `memo_not_accepted` | 409 | No | Grant requested before acceptance |
| `counter_invalid` | 400 | No | Counter expands scope, TTL, or calls |
| `idempotency_conflict` | 409 | No | Same key, different request |
| `grant_expired` | 401 | No | Grant is past `exp` |
| `grant_audience_mismatch` | 403 | No | Grant is for another seller or agent |
| `grant_replayed` | 401 | No | `jti` already used |
| `grant_revoked` | 401 | No | Grant is revoked |
| `grant_proof_invalid` | 401 | No | DPoP or mTLS proof missing/invalid |
| `revoked` | 403 | No | Key, agent, or org is revoked |
| `stale_manifest` | 409 | Yes | Manifest is expired; re-resolve |
| `revocation_stale` | 503 | Yes | Revocation list is too old to trust |
| `cursor_expired` | 410 | Yes | Pagination cursor is no longer valid |
| `rate_limited` | 429 | Yes | Retry after `retry_after_seconds` |
| `payload_too_large` | 413 | No | Request or manifest exceeds limits |
| `unsupported_media_type` | 415 | No | Wrong content type |
| `dependency_unavailable` | 503 | Yes | HSM, index, or revocation dependency is down |
| `internal_error` | 500 | Yes | Unexpected server error; no internals leaked |

## 4. MCP mapping

- Malformed JSON-RPC, unknown method, missing `_meta`: JSON-RPC error
  (`-32700`, `-32600`, `-32601`, `-32602`).
- Unknown tool: `-32602` with `Unknown tool: <name>`.
- Domain failure: a normal result with `isError: true` and a text block that
  includes the stable `code` and an actionable sentence.
- A grant is never returned in a cacheable result.
- Errors never include a token, a signature, or a raw payload.

Example tool error:

```json
{
  "content": [
    {
      "type": "text",
      "text": "memo_state_invalid: memo memo_01J is accepted; open a new memo to change terms."
    }
  ],
  "isError": true
}
```

## 5. Retry guidance

- `retryable: true` with `retry_after_seconds`: retry after the delay with
  jitter, capped at three attempts.
- `stale_manifest`: re-resolve, do not retry the same digest.
- `revocation_stale`: refresh the signed list before proceeding.
- `grant_expired`: request a new grant; do not reuse the old one.
- `grant_replayed`: treat as a security event; do not retry.
- `idempotency_conflict`: generate a new key only after reviewing the original
  request.

## 6. Logging

- Log the `request_id`, `code`, route, and latency.
- Do not log bearer tokens, grants, DPoP proofs, or manifest bodies.
- A hash of a grant is acceptable for correlation; the token itself is not.
