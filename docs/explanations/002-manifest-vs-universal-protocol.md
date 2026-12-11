# 002 — One Manifest, Not a Universal Agent Protocol

## Decision

afDNS standardizes a signed manifest and a consent contract. It does not
standardize how agents exchange tasks or payloads.

## Context

A2A, MCP, ARD, and HTTP solve different problems:

- A2A describes agent-to-agent tasks and messages.
- MCP describes how a host exposes tools, resources, and prompts to a model.
- ARD describes catalogs and search across registries.
- HTTP/OpenAPI describes request/response APIs.

Trying to replace them with one protocol means choosing a winner and forcing
every organization to rewrite its runtime.

## Options

| Option | What is standardized | Cost |
|---|---|---|
| **Universal runtime** | One protocol for all interaction | Huge; breaks existing agents |
| **Manifest + consent** | Discovery, consent, authorization | Payload compatibility remains the parties' problem |
| **Gateway translation** | A central gateway translates protocols | Complex, stateful, sees payloads |

## Why this choice

- The common problem is not “agents cannot talk.” It is “a buyer cannot find,
  evaluate, and get authorized to use an agent across organizational
  boundaries.”
- A manifest can point at an A2A card, an MCP endpoint, an ARD catalog, or an
  OpenAPI document without pretending they are the same.
- Organizations keep their runtime and their investment. Adoption is additive.
- It aligns with the Internet pattern: a common metadata layer, not a common
  application payload.

## Trade-offs

- A buyer that speaks only MCP cannot use an A2A-only seller without an adapter.
- The manifest must be maintained as the agent changes; stale metadata is a real
  failure mode.
- The root cannot guarantee that a seller's declared protocol matches its
  actual behavior.
- Cross-protocol semantics, such as task cancellation or streaming, are not
  normalized.

## When to revisit

If one runtime protocol becomes dominant and its metadata is sufficient for
discovery and consent, the manifest can shrink to a profile of that protocol.
If cross-protocol translation becomes a commodity, an optional adapter layer
can be added without changing the control plane.
