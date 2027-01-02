---
name: i8-local-lab
description: >
  Set up one complete local test system that runs official roles of core and
  custom roles from their own repositories side by side (make compose-lab).
  Trigger when the operator wants to try several products together on the own
  machine, or asks for a local test system with custom roles. Infinito.Nexus
  specific.
routines: []
---

# Local Lab

Follow the instructions from AGENTS.md, then deploy the system from one lab file with `make compose-lab lab=<file>`.

## Lab file

The file describes the whole system, so the same command sets it up again. Keep it outside of this repository: it names local paths and may name private repositories.

```yaml
custom:
  - /path/to/checkout/roles/web-app-cst-example
apps:
  - web-app-erpnext
disable: [matomo, dashboard, prometheus, email, design]
variant: 0
vars:
  applications:
    web-app-cst-example:
      services:
        example:
          version: local
```

- `custom`: absolute role directories. Each is deployed from the working tree of its checkout, uncommitted changes included. A role that `meta/official_roles.yml` lists runs as a fork instead of its pinned version.
- `apps`: official roles the custom ones need or that are tested beside them.
- `disable`: every core service the test does not need. Ask the operator once which ones matter and write the answer into the file.
- `vars`: inventory variables, for example images built from the checkout instead of pulled.

## Steps

1. Look for an existing lab file first; write a new one only when none fits.
2. Work in a parallel checkout of its own (`i8-worktree-create`), so no other stack is replaced. Only one deploy runs at a time.
3. Run `make compose-lab lab=<file>`. It pulls the custom roles, deploys everything in one run and prints the standard address of each role; addresses that only a variant or the `vars` of the lab add are not in that list. The default mode `initialize` also takes changed `vars` onto a running system and keeps its data; `mode=update` is faster but keeps the inventory as it is. `mode=reinstall` deletes every data volume: ask the operator first. A lab never goes through the runner pool, which takes over neither its variables nor its mounts: where `.env` routes deploys there, set `INFINITO_DEPLOY_VIA_POOL=false` for this call.
4. The addresses need `make network-dns-setup` after every new or removed parallel checkout, and `make network-trust-ca` after the first deploy of a new or recreated stack. Both need root and run in the lab's checkout, so hand them to the operator.
5. Open every printed address before reporting it. On a red run follow `i8-iterate-compose`.
6. End with `make compose-down` and `make roles-clean`, only when the operator no longer needs the system.
