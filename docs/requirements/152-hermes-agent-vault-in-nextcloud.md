# 152 - Hermes Agent Vault in Nextcloud

## User Story

As the operator of a walle instance (Hermes on a small host such as walle-robot), I want Hermes to keep, open, change and create its own credentials in a KeePassXC database that lives in its own Nextcloud, so that I can read and edit the same database with KeePassXC, no secret ever passes through a chat, and Hermes can sign up for and log in to services (e-mail first) on its own.

## Decisions

- Operator decisions 2026-12-14: 39129ae32382dc5e (inventory vault plus self-managed credentials, own accounts, e-mail, broad rights), 22d831e4213a96bd (the identity `walle@veen.world` already exists), 4f638eae34044be2 (KeePassXC database in the cloud, Nextcloud is the single point of truth, Hermes decrypts and opens it itself), 9a3b6d6761138110 (a real GitHub account for WALL-E).
- Identity: Hermes acts as `walle@veen.world`, its own account at auth.veen.world with its own mailbox and its own Nextcloud on cloud.veen.world; it never uses the operator's account or sessions.
- Bootstrap: exactly two values live in the inventory vault under `applications.web-app-hermes.credentials`: `vault_nextcloud_app_password` (a Nextcloud app password of `walle`, created by the operator) and `vault_master_password`. The deploy writes them into a 0600 file on the Hermes volume; they never reach the Hermes memory, prompts or logs.
- Single point of truth: one KeePassXC database, by default `/Credentials/walle.kdbx` in walle's Nextcloud (`services.hermes.vault.path`). The operator gets it as a Nextcloud share and opens it with KeePassXC.
- Hermes reads and writes the database through one vault tool: list, show, add, edit with a generated password, and delete with confirmation. Each write downloads the file with its ETag, changes it with `keepassxc-cli`, and uploads it with `If-Match`; on HTTP 412 it downloads again, merges with `keepassxc-cli merge` and retries, so a concurrent edit by the operator is never lost.
- Other credentials, the GitHub token of WALL-E's account included, live in the database, not in the inventory. A service that needs a credential at start (an MCP server) gets it from the vault tool at start-up.
- Guardrails: deleting, paying, sending mail to a new recipient, public shares and account deletion need an operator confirmation; every vault write and every confirmation is logged without values. Revoking the Nextcloud app password and changing the master password stops all access at once.
- Trust boundary (operator decision 2026-12-14 c1975c10323d9e28): the bootstrap secret is readable by the agent itself, so the confirmation and the masking hold against mistakes, not against a hijacked agent. The vault stays opt-in, and the role README states this limit.
- Infinito accounts are created through `svc-ai-agent-provisioner` on the operator's approval; accounts outside Infinito Hermes registers itself with `walle@veen.world` and stores in the database.

## Out of Scope

- OpenBao as the agent store (kept as the platform store; decision 4f638eae34044be2 chose KeePassXC).
- The operator's own mailbox or sessions.
- A second identity provider for walle.

## Approach

```mermaid
flowchart LR
    I[inventory vault: app password + master] --> D[deploy: 0600 bootstrap file]
    D --> T[Hermes vault tool]
    T -- WebDAV GET/PUT If-Match --> N[(cloud.veen.world: walle/Credentials/walle.kdbx)]
    O[Operator KeePassXC] -- Nextcloud share --> N
    T --> H[Hermes: logins, sign-ups, GitHub token, MCP start-up]
    H -- irreversible action --> C[operator confirmation]
```

## Acceptance Criteria

- [ ] web-app-hermes ships `keepassxc-cli` and the vault tool; the tool reads the bootstrap file only, and refuses to start when either value is missing.
- [ ] A deploy with the two inventory values creates the database at the configured path when it does not exist yet, and leaves an existing one untouched.
- [ ] Hermes can list, show, add, edit and generate entries; delete asks for a confirmation.
- [ ] A concurrent edit (the operator changes an entry while Hermes writes) ends with both changes in the database.
- [ ] No vault value appears in a Hermes log, memory file, prompt or the deploy log.
- [ ] Hermes logs in to the `walle@veen.world` mailbox with credentials from the database.
- [ ] The GitHub MCP server of Hermes starts with WALL-E's token from the database and can comment on a pull request.
- [ ] The README of web-app-hermes documents set-up, sharing the database with the operator, and revocation.

## Tests

- [ ] Unit tests of the vault tool against a fake WebDAV server: create, read, write, 412 then merge, missing bootstrap value, refusal without confirmation.
- [ ] A negative control: a write without `If-Match` support on the server fails loudly instead of overwriting.
- [ ] A lint that no Hermes template or task prints a vault value.
