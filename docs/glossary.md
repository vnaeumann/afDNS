# Glossary — afDNS

| Term | Meaning |
|---|---|
| **afDNS** | The control plane for agent discovery, consent, and connection authorization described in this repository |
| **Agent** | A service that performs work on behalf of a user or another agent; may be LLM-backed or deterministic |
| **Agent Card** | A2A metadata document describing an agent, its skills, endpoint, and auth |
| **Agent pointer** | Mutable record mapping `(org_id, agent_id)` to the current manifest digest and freshness; cached for 60 seconds |
| **A2A** | Agent-to-Agent protocol; task and message exchange between agents |
| **ARD** | Agentic Resource Discovery; a search-first federation model where registries publish catalogs |
| **Audit event** | Append-only record of a memo, grant, revocation, delisting, or connection authorization |
| **Buyer** | The organization or agent requesting a connection |
| **Seller** | The organization or agent accepting a connection |
| **Control plane** | Discovery, consent, grants, revocation, audit; does not carry payloads |
| **Data plane** | The direct session between buyer and seller; carries tasks and payloads |
| **Delegation** | The root's signed grant of a namespace or index entry to an organization |
| **Delisting** | Removing an organization's delegation and index entries; revoking grants; preserving audit |
| **Digest** | SHA-256 hash of a manifest's canonical bytes; used as the immutable content address |
| **Discovery** | Search and resolve operations over normalized manifest metadata |
| **DPDP** | India's Digital Personal Data Protection Act, 2023 |
| **DPoP** | Demonstrating Proof of Possession; binds a token to a client key |
| **Entitlement** | Optional pre-approved policy for a repeat pair; not a bearer credential |
| **Grant** | Short-lived, audience-bound, proof-of-possession credential for one seller and agent |
| **HSM** | Hardware Security Module; tamper-resistant device that holds a private key and signs inside it |
| **JWT** | JSON Web Token; a signed claims document in `header.payload.signature` form. Signed, not encrypted |
| **JWKS** | JSON Web Key Set; public keys used to verify signatures |
| **KMS** | Key Management Service; a managed API for keys, often backed by an HSM |
| **Manifest** | Signed, immutable metadata document describing an agent and its protocols |
| **Manifest by digest** | The manifest fetched by its content hash; immutable, so the same digest always returns the same bytes |
| **MDI** | Minimum Discovery Information; DAWN's term for the smallest useful discovery record |
| **Memo** | Structured connection request and consent record between buyer and seller |
| **MCP** | Model Context Protocol; host-to-tool protocol for tools, resources, and prompts |
| **Namespace** | The naming scope delegated to an organization; final model is open |
| **Opaque ID** | An identifier with no embedded meaning; `org_id` and `agent_id` are opaque |
| **Org** | An admitted organization that controls agents and keys |
| **Revocation** | Invalidation of a grant, key, agent, or organization delegation |
| **Revocation list** | Signed, versioned, append-only list of revocation entries with a short cache TTL |
| **Root registry** | The afDNS-operated authority for delegation, index, policy, and revocation |
| **Session grant** | The grant used for one connection or short session; default 1 hour, max 24 hours with approval |
| **Spec** | The normative contract for objects, states, crypto, errors, and bindings; not the code and not the operated root |
| **TTL** | Time to live; the maximum age of a cached or issued object before it must be refreshed or rejected |
| **UAP** | Placeholder unit of account for price metadata; no payment semantics |
| **`user_ref`** | Pseudonymous reference to a user; the raw identity mapping stays with the organization |
