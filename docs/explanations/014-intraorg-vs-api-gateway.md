# 014 — Internal afDNS vs an API Gateway

## Decision

The internal enterprise product is a private afDNS control plane plus an
optional local gateway. It is not an API gateway replacement. The gateway
enforces grants and meters usage; afDNS provides the registry, consent, and
policy.

## Context

A company that wants to audit which agents used by whom, and how much, may
already have an API gateway. The gateway handles auth, rate limits, and request
logs. What it does not handle is agent identity, agent-to-agent consent, or
cross-protocol discovery.

## Comparison

| Capability | API gateway | Private afDNS |
|---|---|---|
| Endpoint auth | Yes | Delegates to the seller; grants at the agent layer |
| Agent identity | No | Yes: org, agent, version, capabilities |
| Cross-protocol discovery | No | A2A, MCP, ARD, HTTP metadata |
| Consent record | No | Memo and approval |
| Delegation | Limited | User → agent → agent, with `user_ref` |
| Usage metering | Per route | Per agent, per grant, per user_ref |
| Payload inspection | Possible | Explicitly out of scope |

## Why this choice

- The unit is different. An API gateway asks “may this client call this route?”
  afDNS asks “may this agent, on behalf of this user, connect to that agent, for
  this capability, under this policy?”
- A company with one team, one protocol, and one gateway does not need afDNS.
  A company with many teams, agents, vendors, and protocols does.
- The local gateway is the enforcement and metering point. Without it, usage is
  self-reported and unverifiable. The gateway is planned, not built in this
  phase.
- It lets the enterprise keep raw user IDs locally and send only `user_ref` to a
  shared root, if one is used.

## Trade-offs

- afDNS plus a gateway is more moving parts than a gateway alone.
- The gateway must be in the path to meter accurately, which adds a hop.
- The agent layer is new; platform teams may not understand why it is separate.
- For a small deployment, a service catalog and a gateway are enough.

## When to revisit

If the internal product is only telemetry, sell a gateway, not afDNS. If the
product is agent governance and cross-team discovery, afDNS is the control
plane and the gateway is the meter. Do not build the telemetry gateway until
the registry and memo flow are stable.
