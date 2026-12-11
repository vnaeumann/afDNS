# 007 — MCP, A2A, ARD, and HTTP: Discover All, Translate None

## Decision

afDNS indexes metadata for A2A, MCP, ARD, and HTTP. It does not translate
between them. The manifest declares the protocol; the buyer picks a compatible
one.

## Context

The protocols are not interchangeable:

| Protocol | Direction | Unit | Discovery artifact |
|---|---|---|---|
| A2A | Agent to agent | Task, message | Agent Card |
| MCP | Host to tool | Tool call, resource, prompt | Server metadata and `tools/list` |
| ARD | Registry to client | Catalog query/result | Catalog entry |
| HTTP | Client to service | Request/response | OpenAPI document |

They also have different auth models, streaming behavior, and error semantics.

## Options

| Option | Buyer experience | Cost |
|---|---|---|
| **One runtime protocol** | Uniform | Forces every seller to rewrite |
| **Gateway translation** | Uniform | Stateful, payload-aware, brittle |
| **Common metadata, native runtime** | Buyer chooses | Buyer needs a compatible protocol |

## Why this choice

- afDNS's job is to help a buyer find and get authorized to use an agent. It is
  not to make an A2A task look like an MCP tool call.
- Organizations keep their runtime and their investment.
- A manifest can point at each protocol's native metadata, so the buyer can use
  the protocol it already supports.
- It avoids a central gateway that terminates TLS, parses payloads, and becomes
  a privacy and latency problem.

## Trade-offs

- A buyer that only speaks MCP cannot call an A2A-only seller. It needs an
  adapter or a different seller.
- The manifest must be kept current as protocols and endpoints change.
- Cross-protocol semantics, such as cancellation, progress, and streaming, are
  not normalized.
- “Interoperability” can be oversold. Say “discovery and authorization
  interoperability,” not “payload interoperability.”

## When to revisit

If a single protocol becomes dominant, the manifest can become a profile of
that protocol. If a protocol-translation layer becomes reliable and cheap, it
can be an optional adapter, separate from the control plane.
