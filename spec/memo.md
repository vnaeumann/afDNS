# Memo — Connection Request and Consent

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Schema | [`schemas/memo.schema.json`](schemas/memo.schema.json) |

## 1. Purpose

A memo is the structured consent record between a buyer and a seller. It
records what the buyer wants, what the seller accepts, and the terms that bound
the grant. No grant is issued without an accepted memo or an explicit
auto-approval policy.

A memo is not a payload. It contains terms, not task data.

## 2. Memo object

```json
{
  "memo_id": "memo_01J...",
  "schema_version": "0.1.0",
  "state": "sent",
  "buyer": {
    "org_id": "org_01JBANKA",
    "agent_id": "agt_01JACCOUNT",
    "user_ref": "usr_ref_7"
  },
  "seller": {
    "org_id": "org_01JBANKB",
    "agent_id": "agt_01JDISPUTE"
  },
  "purpose": "resolve a disputed card transaction",
  "scopes": ["dispute:read", "dispute:respond"],
  "data_classes": ["transaction_id", "customer_reference"],
  "requested_ttl_seconds": 3600,
  "approved_ttl_seconds": null,
  "max_calls": 100,
  "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
  "approval": "human",
  "callback": "https://bank-a.example/afdns/callback",
  "created_at": "2026-11-20T10:00:00Z",
  "expires_at": "2026-11-21T10:00:00Z",
  "buyer_signature": {"alg": "EdDSA", "kid": "...", "jws": "..."},
  "seller_signature": null,
  "counter": null
}
```

### Required

| Field | Type | Notes |
|---|---|---|
| `schema_version` | string | `0.1.0` |
| `state` | enum | Server-controlled |
| `buyer` | object | `org_id`, `agent_id`, optional `user_ref` |
| `seller` | object | `org_id`, `agent_id` |
| `purpose` | string | 1–500 chars; no payload |
| `scopes` | array | At least one; subset of the agent's declared capabilities |
| `data_classes` | array | What the buyer intends to send |
| `requested_ttl_seconds` | integer | 60–86400 |
| `max_calls` | integer | 1–1000000 |
| `price_ack` | object | UAP metadata; use `amount: 0` when the agent has no price |
| `approval` | enum | `human`, `policy`, `auto` |
| `created_at` | string | Server-set |
| `expires_at` | string | Server-set; memo TTL |
| `buyer_signature` | object | JWS over the memo terms |

### Optional

| Field | Type | Notes |
|---|---|---|
| `approved_ttl_seconds` | integer | Set by the seller on acceptance |
| `counter` | object | Narrower terms proposed by the seller |
| `seller_signature` | object | JWS over the acceptance or counter |
| `callback` | string | HTTPS URL for state notifications |
| `labels` | object | Bounded key/value tags; no payload |

## 3. State machine

```
draft ──submit──► sent ──view──► viewed ──accept──► accepted ──grant──► grant_issued ──use──► active
  │                 │              │                  │
  │                 │              ├──counter──► countered ──accept──► accepted
  │                 │              └──deny─────► denied
  └──expire─────────┴──expire──────────────────► expired
active ──complete──► completed
active ──fail──────► failed
any ────revoke─────► revoked
```

- The root enforces the transitions.
- Any other transition returns `memo_state_invalid`.
- `accepted` terms are immutable. A change creates a new memo version with
  `supersedes_memo_id`.
- `expires_at` applies to the memo. A grant may expire earlier, never later than
  the approved TTL.

## 4. MCP tools

### `request_connection`

Buyer creates a memo.

```json
{
  "seller_org_id": "org_01JBANKB",
  "seller_agent_id": "agt_01JDISPUTE",
  "purpose": "resolve a disputed card transaction",
  "scopes": ["dispute:read", "dispute:respond"],
  "data_classes": ["transaction_id"],
  "requested_ttl_seconds": 3600,
  "max_calls": 100,
  "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
  "approval": "human",
  "idempotency_key": "01J..."
}
```

Returns `{memo_id, state, expires_at, seller}`.

### `get_memo`

Buyer or seller reads a memo they are party to. Other parties get `forbidden`.

### `list_memos`

Lists memos by role (`buyer` or `seller`), state, cursor, and limit.

### `respond_to_memo`

Seller accepts, denies, or counters.

```json
{
  "memo_id": "memo_01J...",
  "action": "accept",
  "approved_ttl_seconds": 3600,
  "seller_signature": {"alg": "EdDSA", "kid": "...", "jws": "..."}
}
```

A counter:

```json
{
  "memo_id": "memo_01J...",
  "action": "counter",
  "counter": {
    "scopes": ["dispute:read"],
    "approved_ttl_seconds": 1800,
    "max_calls": 50,
    "price_ack": {"unit": "UAP", "amount": 10, "mode": "per_call"}
  },
  "seller_signature": {"alg": "EdDSA", "kid": "...", "jws": "..."}
}
```

A counter MUST NOT expand scope, TTL, or call count beyond the request. The
buyer accepts or rejects the counter; acceptance produces a new memo version.

### `cancel_memo`

Buyer or seller cancels a memo before a grant is issued.

### After acceptance

The buyer calls `issue_grant` with the `memo_id` and its proof-of-possession
key. The grant tool is defined in `grant.md`; it returns the signed JWT and the
`grant_id`.

## 5. Auto-approval

A seller may configure a policy:

```json
{
  "buyer_org_id": "org_01JBANKA",
  "agent_id": "agt_01JDISPUTE",
  "allowed_scopes": ["dispute:read"],
  "max_ttl_seconds": 1800,
  "max_calls": 50,
  "approval": "policy"
}
```

If a request matches, the root records an `auto_approved` decision with the
policy version and issues the grant after the normal checks. The memo is still
created and visible to both parties.

Auto-approval MUST NOT bypass:

- seller or buyer delisting;
- key or agent revocation;
- scope, TTL, or call caps;
- data-class restrictions;
- a human-approval requirement for a protected data class.

## 6. Signatures

- The buyer signs the request terms with its organization key.
- The seller signs the acceptance or counter with its organization key.
- The root verifies both signatures and records the digests.
- The root co-signs the resulting grant, binding it to `memo_id` and the
  accepted terms.
- A signature covers the canonical terms, not the mutable `state` field.

## 7. Expiry and revocation

- A memo expires after `expires_at`, default 24 hours.
- An expired memo cannot produce a grant.
- Either party may revoke an accepted memo before a grant is issued; after
  issuance, revoke the grant.
- Revoking a memo or grant never deletes the audit record.

## 8. Privacy

- `purpose` is bounded free text; do not put payloads, secrets, or personal data
  in it.
- `user_ref` is pseudonymous in the shared root. Raw user IDs stay with the
  organization.
- The root stores the terms and a hash; attachments are out of scope.
- Memo access is limited to the buyer, the seller, and auditors with the
  appropriate scope.

## 9. Errors

| Condition | Code |
|---|---|
| Buyer or seller not a party | `forbidden` |
| Invalid transition | `memo_state_invalid` |
| Counter expands terms | `counter_invalid` |
| Expired memo | `memo_expired` |
| Missing or invalid signature | `invalid_signature` |
| Duplicate idempotency key with different terms | `idempotency_conflict` |
| Auto-approval policy does not match | `approval_required` |
