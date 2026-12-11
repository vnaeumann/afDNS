# 016 — Python as the Reference Implementation

## Decision

Use Python for the reference control plane, MCP server/client, SDK, local
registry, and test harness. Keep the protocol language-neutral. Move only a
specific performance-critical component to Go or Rust if it outgrows Python.

## Context

The first job is a correct, readable reference that a bank or a standards
reviewer can inspect. The protocol artifacts are JSON Schema, JWS, and HTTP; the
implementation language should not leak into the wire format.

## Options

| Option | Speed of development | Runtime performance | Ecosystem |
|---|---|---|---|
| **Python** | High | Moderate | Strong for HTTP, crypto, testing |
| **TypeScript** | High | Moderate | Strong for MCP clients and web |
| **Go** | Moderate | High | Strong for network services |
| **Rust** | Low | Highest | Strong safety, smaller ecosystem |

## Why this choice

- Python is fast to write and easy to review. For a protocol draft, clarity
  beats throughput.
- FastAPI, Pydantic, `cryptography`, and PyJWT cover the control plane.
- pytest and Hypothesis are good for state-machine and failure tests.
- The MCP Python SDK is mature; a Python server is a useful reference for
  organizations.
- The performance-critical path, if any, is grant signing and verification at
  the edge. That can be a small Go/Rust service behind the same interface.

## Current status

The reference implementation is in [`../../impl/`](../../impl/). It uses
`cryptography` for Ed25519/JWS, `jsonschema` for validation, FastAPI for HTTP,
and `mcp` 2.x for the MCP binding. The first experiments confirm the GIL and
single-writer limits described below; see
[`../../impl/experiments/RESULTS.md`](../../impl/experiments/RESULTS.md).

## Trade-offs

- Python's GIL and per-request overhead may limit a high-QPS edge signer.
- Packaging and deployment are heavier than a static Go binary.
- Type safety is weaker; Pydantic and mypy reduce the risk.
- A Python reference does not prove that a Go or Rust implementation will be
  wire-compatible; the conformance suite must.

## When to revisit

If the edge signer or verifier cannot meet a measured SLO in Python, move that
component only. Do not rewrite the registry, SDK, and tests at the same time.
Keep the protocol artifacts and conformance tests language-neutral so a second
implementation is possible.
