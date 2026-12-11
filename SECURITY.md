# Security Policy

## Reporting a vulnerability

Do not open a public issue for a security vulnerability.

Send a report to the security contact published by the root operator. Until a
contact is published, open a private security advisory in the repository where
the affected component lives.

Include:

- the affected component and version;
- a reproduction or a precise description;
- the impact you believe it has;
- any suggested mitigation;
- whether you plan to disclose it.

## Scope

In scope:

- manifest signature or digest bypass;
- grant forgery, audience confusion, replay, or proof-of-possession bypass;
- memo state-machine bypass or consent forgery;
- revocation or delisting bypass;
- cross-tenant access in a private deployment;
- SSRF, JSON bombs, or denial of service in the control plane;
- secret exposure in logs or errors.

Out of scope:

- the security of a seller's agent, model, or payload;
- payment fraud or settlement;
- social engineering;
- vulnerabilities in third-party dependencies that are already public and
  fixed upstream, unless the project pins the vulnerable version.

## Disclosure

The project will acknowledge a report, assess it, and coordinate a fix and a
disclosure date. Do not publish details before a fix or a coordinated date.

## Non-claims

afDNS proves authorization, not behavior. A valid grant does not prove that a
seller stayed within scope, that a model behaved safely, or that a payload was
handled correctly.
