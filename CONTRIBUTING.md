# Contributing to afDNS

## Status

This repository contains the specification, documentation, and a runnable
reference implementation in [`impl/`](impl/). The three-repository split is
planned; see [`docs/development.md`](docs/development.md).

## Ways to contribute

- **Specification:** clarify a requirement, fix a contradiction, add a
  conformance test, or document an alternative.
- **Security:** review the threat model, the grant model, or the revocation
  rules.
- **Interoperability:** map a manifest to A2A, MCP, ARD, or HTTP and report
  where the mapping loses information.
- **Implementation:** review or extend `impl/`; the separate `afdns-mcp` and
  `afdns-dev-registry` repositories are planned.

## Decision records

Every material design decision belongs in `docs/explanations/`. Use the existing
format:

1. Decision.
2. Context.
3. Options compared.
4. Why this choice.
5. Trade-offs.
6. When to revisit.

A change that reverses an earlier decision must update or supersede the
original note; it must not silently edit the conclusion.

## Specification changes

The full process is in [`docs/development.md`](docs/development.md). In short:

- Open an issue describing the problem, the current text, and the proposed
  change.
- Update the schema, the examples, and a conformance case in the same change.
- A breaking change requires a major version and a migration note; additive
  changes are minor versions.
- Do not claim implementation, scale, payment, or DAWN adoption without
  evidence.

## Style

- Use RFC 2119/8174 terms only when they are normative.
- Prefer concrete nouns and active verbs.
- Name the alternative that was rejected; do not present a choice as obvious.
- Keep examples consistent with the schemas.
- Use `afDNS` for the system, `afdns` for repository or package names.
- Use `org.afdns.test` only for development.

## License and sign-off

Contributions are accepted under Apache-2.0. Sign off your commits with the
Developer Certificate of Origin:

```
Signed-off-by: Your Name <you@example.com>
```

Use `git commit -s`. Do not add a CLA.

## Security

Do not open a public issue for a vulnerability. Follow `SECURITY.md`.
