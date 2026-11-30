# 141 - MCP OAuth Through Keycloak Per User

## User Story

As a person running Claude Code, Codex, Cursor or Pi on a workstation, I want a public MCP adapter to admit me with my own Keycloak sign-in, so that every tool call is audited under my name and losing one laptop means revoking one session, not rotating a bearer that every client shares.

## Context

- A public adapter surface admits a caller by the provider's bearer alone. [136](136-mcp-adapter-per-consumer-bearers.md) gives every internal client (Open WebUI, Hermes, OpenClaw, Flowise) a derived bearer of its own. That is a service identity: it names the client application, never the person behind a workstation.
- `dsk-mcp-remote` hands each workstation harness a bearer today. The person using it is invisible to the adapter's audit record, and revocation is per bearer, not per person.
- The MCP specification defines OAuth 2.1 authorization for remote servers, discovered through protected-resource metadata. Claude Code, Codex and Cursor each ship a client for it.
- This requirement is complementary to 136: 136 covers the service identity of internal clients, 141 covers the human identity of workstation harnesses.

## Decisions (proposals, NOT operator-confirmed)

1. **Keycloak is the authorization server.** A public adapter accepts a Keycloak access token for the platform realm. No second identity provider is introduced.
2. **The adapter validates the token itself.** It checks the signature against the realm's JWKS, the issuer, the audience (the provider's MCP resource) and the expiry, and audits the token's subject. The oauth2 gate of the vhost stays bypassed for the adapter location, as it is today for the bearer.
3. **Discovery follows the MCP specification.** The adapter serves protected-resource metadata naming Keycloak as its authorization server, and answers an unauthenticated call with `401` and a `WWW-Authenticate` header that points at that metadata.
4. **Clients register through a Keycloak policy, not by hand.** One public client per harness kind, or dynamic client registration restricted by a Keycloak client registration policy. Which of the two is open for the operator.
5. **Access stays group-based.** A token is accepted only when its subject is in the provider's `mcp` RBAC group or `administrator`, the same groups that grant the adapter in Open WebUI today.
6. **The bearer path stays as a fallback until migration.** Until every listed workstation uses OAuth, the derived bearer of 136 keeps working. A per-provider switch turns the bearer path off once the migration is done.
7. **Pi gets refresh in its helper.** Pi has no MCP OAuth client, so `infinito-mcp-call` runs the device authorization grant once and refreshes the token itself.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 141"] --> P2{"✅ Operator go on the proposals?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 go" --> A1
    subgraph A["🔐 A · Adapter"]
        A1["🪪 JWT validation: JWKS, issuer, audience, expiry"] --> A2["📄 Protected-resource metadata + WWW-Authenticate"]
        A2 --> A3["👥 Group check: mcp or administrator"]
        A3 --> A4{"🧪 Unit tests green?"}
        A4 -- "🔴 fix" --> A1
    end
    A4 -- "🟢" --> K1
    subgraph K["🏛️ B · Keycloak"]
        K1["📝 Client registration policy or public clients"] --> K2["🎯 Audience mapper per MCP provider"]
    end
    K2 --> H1
    subgraph H["💻 C · Workstation harnesses"]
        H1["🔧 dsk-mcp-remote: OAuth registration for Claude Code, Codex, Cursor"] --> H2["🔄 infinito-mcp-call: device grant + refresh for Pi"]
        H2 --> H3{"🧪 Sign-in and tool call green?"}
        H3 -- "🔴 fix" --> H1
    end
    H3 -- "🟢" --> M1["🔀 Bearer path off per provider after migration"]
    M1 --> D1["🏁 quality-high, commit with OK, draft PR on origin"]
```

## Acceptance Criteria

### Adapter

- [ ] A public adapter accepts a Keycloak access token whose signature verifies against the realm JWKS and whose issuer, audience and expiry are valid, and audits the call under the token's subject.
- [ ] A token with a wrong issuer, a wrong audience, an expired `exp` or a bad signature answers `401`.
- [ ] A valid token whose subject is in neither the provider's `mcp` group nor `administrator` answers `403`.
- [ ] The adapter serves protected-resource metadata that names Keycloak as the authorization server, and an unauthenticated call answers `401` with a `WWW-Authenticate` header pointing at it.

### Keycloak

- [ ] The realm admits the workstation harnesses through a client registration policy or one public client per harness kind, as the operator decides, and no harness needs a client secret.
- [ ] Every token issued for an MCP provider carries that provider's resource as its audience.

### Harnesses

- [ ] `dsk-mcp-remote` registers an OAuth server entry, without a bearer, in Claude Code, Codex and Cursor for every listed server that offers OAuth.
- [ ] `infinito-mcp-call` obtains a token through the device authorization grant, stores it with mode `0600`, refreshes it before expiry and never prints it.

### Migration

- [ ] The bearer path keeps working beside OAuth until a per-provider switch turns it off, and with the switch off a bearer answers `401`.

### Documentation

- [ ] `roles/svc-ai-mcp-adapter/README.md` and `roles/dsk-mcp-remote/README.md` describe the OAuth sign-in, the group check, the fallback and the switch.

## Tests

- **Unit**
  - [ ] Adapter token validation against a local JWKS: valid token, wrong issuer, wrong audience, expired, bad signature, missing group.
  - [ ] Protected-resource metadata and the `WWW-Authenticate` header of a `401`.
  - [ ] `dsk-mcp-remote` renders the OAuth entry for Claude Code, Codex and Cursor from one inventory entry, with no bearer in any file.
  - [ ] `infinito-mcp-call` against a fake token endpoint: device grant, refresh before expiry, token file mode `0600`.
- **Integration**
  - [ ] After a deploy with Keycloak and one public adapter, a token for a user in the `mcp` group lists the tools, and a token for a user outside it answers `403`.
  - [ ] With the bearer switch off, the provider's bearer answers `401`.
- **E2E**
  - [ ] A Playwright spec signs in through Keycloak's device verification page, and the waiting `infinito-mcp-call` then completes a read probe.
