# 011 — Three Repositories, Open Core

## Decision

Release three separate repositories: `afdns-spec`, `afdns-mcp`, and
`afdns-dev-registry`. Keep the operated root registry, its keys, admission, and
delisting policy out of the open-source set.

Status: the reference implementation currently lives in `impl/` inside
`afdns-spec` so it can be reviewed and tested together. Splitting it into
`afdns-mcp` and `afdns-dev-registry` remains the target; the module
boundaries in `impl/CONTRACT.md` are chosen to make that split mechanical.

## Context

The project has three kinds of artifact:

1. a specification that standards bodies and implementers read;
2. an MCP server and client that organizations install;
3. a local registry that lets people run the system without the operated root.

Putting them in one repository simplifies releases but couples the spec to the
implementation. Putting everything in the open, including the root, makes it
easy for anyone to run a competing root but does not make NPCI's operation
trusted.

## Options

| Option | Release overhead | Spec independence | Adoption |
|---|---|---|---|
| **Monorepo** | Low | Weak; spec tags mix with code | Easy to try |
| **Three repos** | Medium | Strong | Clear roles |
| **Fully open root** | High | Strong | Anyone can fork the root |

## Why this choice

- The spec must be readable and stable without a Python release cadence.
- The MCP server and the dev registry have different release cadences and
  different audiences; separating them keeps compatibility explicit.
- The root registry is an operated trust service. Its value is governance, key
  custody, and admission, not secret code. Open-sourcing the code would not
  make a fork trusted; keeping it closed avoids implying that it would.
- Three repos match the three artifacts a contributor or adopter needs.

## Open-source scope

| Artifact | Open | Operated |
|---|---|---|
| Protocol and schemas | Yes | — |
| MCP server and client | Yes | — |
| Dev registry | Yes | — |
| Examples and conformance tests | Yes | — |
| Root registry code | No | Yes |
| Root keys, admission, delisting | No | Yes |
| Marketplace, payments | No | Later |

## Trade-offs

- Three repos mean three CI pipelines, three release notes, and a compatibility
  matrix. For a small team, that is real overhead.
- Version skew is the main risk. Pin each implementation to a spec version and
  test the matrix.
- Users may expect one `pip install` that includes everything. Provide a
  meta-package or a quickstart that installs the matching versions.
- Keeping the root closed invites “open the root” pressure. The answer is
  governance, not code: a fork of the code is not the trusted root.

## When to revisit

If the team cannot sustain three releases, merge `afdns-mcp` and
`afdns-dev-registry` first; keep the spec separate. If an independent body takes
over the root, the root code may be opened under the same governance, but that
is a separate decision.
