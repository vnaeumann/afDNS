# Manifest — Signed Agent Metadata

| Field | Value |
|---|---|
| Spec | afDNS 0.1.0-draft |
| Status | Draft |
| Schema | [`schemas/manifest.schema.json`](schemas/manifest.schema.json) |

## 1. Purpose

A manifest is the signed, immutable description of an agent. It is the unit of
discovery and the pointer to one or more runtime protocols. The organization
owns and signs it; afDNS indexes it and returns the digest.

A manifest is not a runtime contract. It does not grant access. Access requires
a memo and a grant.

## 2. Envelope and digest

The wire object is an envelope:

```json
{
  "manifest": { "...": "..." },
  "signature": {
    "alg": "EdDSA",
    "kid": "org_bankb_key_1",
    "jws": "eyJhbGciOiJFZERTQSIsImtpZCI6..."
  }
}
```

- The digest is `sha256:` + SHA-256 over the RFC 8785 canonical bytes of the
  `manifest` object.
- The signature is a JWS compact serialization over the same bytes, with the
  `signature` field absent.
- A manifest is immutable per digest. Any change creates a new digest.
- The root MUST verify the signature, the organization's delegation, the key
  status, and the schema before indexing.
- The root MUST store the digest and normalized fields, not an unsigned copy.

## 3. Fields

### Required

| Field | Type | Description |
|---|---|---|
| `schema_version` | string | `0.1.0` |
| `org_id` | string | Opaque organization identifier |
| `agent_id` | string | Opaque agent identifier, unique within the org |
| `display_name` | string | Human-readable name, 1–120 chars |
| `description` | string | What the agent does, 1–2000 chars |
| `service_type` | enum | `agent`, `tool`, `model`, `workflow` |
| `execution` | enum | `seller-hosted`, `buyer-hosted`, `hybrid` |
| `capabilities` | array | Capability identifiers and summaries |
| `protocols` | array | At least one protocol entry |
| `issued_at` | string | RFC 3339 timestamp |
| `expires_at` | string | RFC 3339 timestamp; manifest freshness bound |
| `visibility` | enum | `public`, `approved-peers`, `private` |

### Optional

| Field | Type | Description |
|---|---|---|
| `version` | string | Human version label; not an identity |
| `documentation_url` | string | HTTPS documentation |
| `contact` | object | Security and support contacts |
| `model_policy` | object | BYOM, allowed providers, no-training, residency |
| `price` | object | UAP amount and pricing mode |
| `data_classes` | array | Data categories the agent may process |
| `sla` | object | Support and response expectations; self-declared |
| `attestations` | array | Signed claims about audits, certifications, evals |
| `extensions` | object | Vendor extensions; ignored by readers that do not know them |

## 4. Capabilities

```json
"capabilities": [
  {
    "id": "dispute.resolve",
    "name": "Resolve a card dispute",
    "description": "Reviews transaction evidence and returns a decision.",
    "input_schema": { "type": "object", "additionalProperties": false },
    "output_schema": { "type": "object" }
  }
]
```

- `id` is stable within the agent.
- `input_schema` and `output_schema` are optional JSON Schemas, defaulting to
  2020-12 if `$schema` is absent.
- Schemas MUST NOT use a network `$ref`; a verifier MUST NOT dereference one
  automatically.
- Capability claims are not verified by the root.

## 5. Protocols

```json
"protocols": [
  {
    "type": "a2a",
    "card": "https://bank-b.example/.well-known/agent-card.json",
    "version": "0.3",
    "auth": "oauth2"
  },
  {
    "type": "mcp",
    "endpoint": "https://bank-b.example/mcp",
    "transport": "streamable-http",
    "auth": "oauth2"
  },
  {
    "type": "http",
    "openapi": "https://bank-b.example/openapi.json",
    "auth": "api-key"
  }
]
```

| Field | Required | Notes |
|---|---|---|
| `type` | Yes | `a2a`, `mcp`, `ard`, `http` |
| `endpoint` | Conditional | Required for `mcp` and `http` |
| `card` | Conditional | Required for `a2a` |
| `openapi` | Conditional | Optional for `http` |
| `transport` | No | For MCP, `streamable-http` in this draft |
| `version` | No | Protocol or card version |
| `auth` | Yes | `oauth2`, `mtls`, `api-key`, `none` |
| `digest` | No | Digest of the referenced card or document, if known |

A manifest MUST contain at least one protocol. A client that does not support
any listed protocol cannot connect; afDNS does not translate.

## 6. Model policy

```json
"model_policy": {
  "byom": true,
  "allowed_providers": ["any"],
  "no_training": true,
  "data_residency": "IN",
  "model_visibility": "seller"
}
```

- `byom`: whether the buyer may bring its own model.
- `allowed_providers`: `["any"]` or a list; self-declared.
- `no_training`: whether buyer data is excluded from training.
- `data_residency`: ISO 3166-1 alpha-2 or `any`.
- `model_visibility`: `seller`, `buyer`, or `shared`.

These are claims, not attestations. A buyer that needs proof requires a
separate attestation.

## 7. Price (UAP placeholder)

```json
"price": {
  "unit": "UAP",
  "amount": 12,
  "mode": "per_call",
  "notes": "Placeholder unit; no payment semantics."
}
```

`mode`: `per_call`, `per_session`, `per_outcome`, `subscription`. `UAP` is a
placeholder and MUST NOT be treated as a currency. Payment is out of scope.

## 8. Visibility and freshness

- `public`: indexed and searchable by any admitted organization.
- `approved-peers`: indexed for organizations on the seller's allowlist.
- `private`: not indexed; used for a private deployment or a direct memo.

`expires_at` bounds freshness. A resolver MUST NOT return an expired manifest
as fresh. An organization SHOULD publish a new digest before expiry.

## 9. Lifecycle

1. **Publish:** sign, submit to the admin API, root verifies and indexes.
2. **Update:** publish a new manifest with the same `agent_id` and a new digest;
   the pointer moves, the old digest remains valid until expiry/revocation.
3. **Withdraw:** publish a tombstone or mark the agent withdrawn; the root
   removes it from discovery and revokes outstanding grants.
4. **Key rotation:** publish the new key in the org registry, then sign new
   manifests with it. The old key remains valid for a documented overlap.

## 10. Validation

A root or client MUST reject a manifest when:

- a required field is missing or the wrong type;
- the signature does not verify;
- the digest does not match;
- the organization is not admitted or the delegation is revoked;
- the key is unknown or revoked;
- a protocol entry is missing its required endpoint/card;
- a schema exceeds the size/depth limit;
- a network `$ref` would be dereferenced automatically;
- `expires_at` is in the past at publish time;
- the visibility is invalid for the caller.

## 11. Example

```json
{
  "manifest": {
    "schema_version": "0.1.0",
    "org_id": "org_01JBANKB",
    "agent_id": "agt_01JDISPUTE",
    "display_name": "Dispute Resolution Agent",
    "description": "Reviews card dispute evidence and returns a decision.",
    "service_type": "agent",
    "execution": "seller-hosted",
    "version": "2.1.0",
    "capabilities": [
      {
        "id": "dispute.resolve",
        "name": "Resolve a card dispute",
        "description": "Returns uphold, reject, or escalate with a reason."
      }
    ],
    "protocols": [
      {
        "type": "a2a",
        "card": "https://bank-b.example/.well-known/agent-card.json",
        "auth": "oauth2"
      },
      {
        "type": "mcp",
        "endpoint": "https://bank-b.example/mcp",
        "transport": "streamable-http",
        "auth": "oauth2"
      }
    ],
    "model_policy": {
      "byom": false,
      "no_training": true,
      "data_residency": "IN",
      "model_visibility": "seller"
    },
    "price": { "unit": "UAP", "amount": 12, "mode": "per_call" },
    "data_classes": ["transaction_id", "customer_reference"],
    "visibility": "approved-peers",
    "issued_at": "2026-11-20T10:00:00Z",
    "expires_at": "2026-11-21T10:00:00Z"
  },
  "signature": {
    "alg": "EdDSA",
    "kid": "org_bankb_key_1",
    "jws": "eyJhbGciOiJFZERTQSIsImtpZCI6..."
  }
}
```
