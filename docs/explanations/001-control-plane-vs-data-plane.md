# 001 — Control Plane, Not a Message Relay

## Decision

afDNS authorizes a connection but does not carry the connection. The buyer and
seller establish a direct A2A, MCP, or HTTP session after the grant is issued.

## Context

A central service could do three different jobs:

1. index agents and authorize connections;
2. relay every message between agents;
3. terminate sessions and inspect payloads.

The first is a control plane. The second and third are data planes. They have
different privacy, latency, failure, and regulatory properties.

## Options

| Option | What the center sees | Latency | Failure scope |
|---|---|---|---|
| **Message relay** | Every payload | Extra hop | Relay outage stops all work |
| **Control plane** | Metadata, memo, grant, events | One setup step | Relay outage affects new connections only |
| **Hybrid** | Metadata by default; payload only on request | Mixed | Mixed |

## Why this choice

- **Privacy.** A relay sees the payloads of every participant. A control plane
  does not. Banks will not route customer data through a third party just to
  discover an agent.
- **Latency and cost.** A relay adds a network hop and bandwidth cost to every
  call. The control plane adds one setup step, then gets out of the way.
- **Failure isolation.** If the control plane is down, existing sessions and
  cached manifests continue. If a relay is down, all traffic stops.
- **Protocol neutrality.** A2A, MCP, and HTTP have different payload shapes.
  Relaying them means terminating and re-originating each protocol. Indexing
  them does not.
- **Regulatory scope.** A relay that sees financial or personal payloads is a
  much larger intermediary than a registry that sees authorization metadata.

## Trade-offs

- afDNS cannot verify that the seller honored the grant or delivered the
  service. It can prove authorization, not behavior.
- A direct connection may fail behind NAT or a private network. An optional
  relay can be added later for those cases, but it must be an explicit,
  scoped exception, not the default.
- Disputes rely on signed receipts and the memo, not on a central transcript.
- The root cannot inspect traffic for fraud or quality.

## When to revisit

Add an optional relay only when a named requirement cannot be met otherwise:
private-network traversal, a regulator that requires inspection, or a seller
that cannot expose an inbound endpoint. Keep it opt-in, per-connection, and
separate from the default path.
