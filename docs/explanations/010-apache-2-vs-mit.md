# 010 — Apache-2.0 over MIT

## Decision

Use Apache-2.0 for code, schemas, and repository documentation. Use a separate
trademark policy for the afDNS name and logo. Use a DCO, not a CLA.

## Context

The project is a protocol with reference implementations, intended for banks,
vendors, and a possible IETF submission. The license affects adoption, patent
risk, and contribution friction.

## Comparison

| Dimension | Apache-2.0 | MIT |
|---|---|---|
| Permission to use commercially | Yes | Yes |
| Patent grant from contributors | Yes | No |
| Trademark grant | No; separate policy | Silent |
| NOTICE file | Required | Not required |
| License complexity | Moderate | Very low |
| Enterprise review | Usually accepted | Usually accepted |
| Standards adoption | Common | Common |
| Copyleft | No | No |

## Why this choice

- Both licenses allow commercial use, hosting, consulting, and sale. The
  difference is not commerce; it is patent and trademark clarity.
- A protocol that banks adopt benefits from an explicit patent grant. It reduces
  the chance that a contributor later asserts a patent over the specification or
  the reference code.
- Apache-2.0's trademark clause keeps the afDNS name from being used to imply
  endorsement. The project still needs a trademark policy; the license is not
  one.
- It is compatible with most commercial and open-source licenses, including
  GPLv3.
- A DCO keeps contribution friction low. A CLA would give the project
  relicensing rights but would discourage some contributors and complicate the
  standards story.

## Trade-offs

- Apache-2.0 is longer and requires a NOTICE file and change notices. That is
  minor overhead.
- Some small SDK consumers prefer MIT's brevity. They can still use
  Apache-2.0 code commercially.
- The patent grant does not cover patents a contributor does not own or
  deliberately withholds; it is not absolute protection.
- The IETF draft text, when submitted, follows the IETF Trust legal provisions,
  not Apache-2.0. Keep the code license and the draft license separate.

## When to revisit

Do not switch to MIT for the spec or the core server. A tiny, dependency-free
example may use MIT if it reduces friction, but mixed licensing inside one
project creates confusion. If legal review finds a specific incompatibility,
address it in that repository, not by relicensing the protocol.
