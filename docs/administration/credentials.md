# Rotating a Role Credential 🔄

One guided command rotates a credential that a role declares in its `meta/secrets.yml`. It explains every step in plain words, asks before it changes anything, prints the exact command of every deploy it runs, and ends with `done` or with the exact commands that undo the run.

Credentials outside a role schema (GitHub, PyPI, SSH, GPG, registry logins, AI provider keys) are out of scope.

## Steps 🪜

```bash
make rotate-credential inventory=<dir> role=<role> step=list
make rotate-credential inventory=<dir> role=<role> step=start name=<credential>
make rotate-credential inventory=<dir> role=<role> step=verify name=<credential>
make rotate-credential inventory=<dir> role=<role> step=complete name=<credential>
```

| Step | What happens |
|---|---|
| `list` | Shows every credential of the role, whether it can be rotated (and why not), its phase and when it was last rotated, and whether the role ships its own rotation tasks. |
| `start` | Copies `host_vars/<host>.yml` to a time-stamped `.backup` file, generates the new value inside the inventory and vault-encrypts it in the same process, moves the old encrypted value to the previous slot, records the rotation, redeploys the role, runs the role's rotation tasks when it has them, then verifies. |
| `verify` | Checks the inventory entry without showing it (the new value decrypts and differs from the previous one), then runs the role's verify step, or the generic probe of the address the role serves. |
| `complete` | After the grace window, removes the previous value, redeploys the role so it drops the old value, runs the role's rotation tasks, then verifies. |

The command reads `<dir>/devices.yml`, `<dir>/host_vars/<host>.yml` and `<dir>/.password`; `host=` defaults to `localhost`. On the local development stack, run it inside the container with `make compose-exec cmd="make rotate-credential ..."`.

## Grace window and emergencies ⏳

The old value stays in its previous slot for the credential's grace window, 7 days unless the role declares another. That is the dual-secret window the GUI's webhook rotation uses, long enough for a weekly job or an offline consumer to pick up the new value. `complete` refuses to run before the window ends.

Pass `emergency=true` only when the old value leaked: `start` then keeps no previous value and `complete` runs at once. The safety copy still holds the leaked value, so the command prints the `rm` to run once the rotation is done.

Running `start` again while a rotation is open creates no new value: it redeploys the role and verifies the value already in the inventory, which finishes a run that stopped after the inventory changed.

## Undo ↩️

Every changing step prints its safety copy, readable by its owner only and never overwritten by a later copy. When a step fails or you stop it, the command prints exactly two lines to run: the `cp` that restores the safety copy, and the redeploy of the role that applies it again.

## Not rotatable 📌

These credentials are pinned with `rotatable: false`; `step=list` prints each with the role's own reason. The 2026-12-07 audit found every pin justified:

| Role | Pinned | Verdict |
|---|---|---|
| `web-app-n8n` | `encryption_key` | One-way re-key today; a guided hook (export credentials, switch key, import) is possible later. |
| `web-app-semaphore` | `access_key_encryption` | No multi-key keyset; a guided hook that re-creates the stored access keys and the signing key is possible later. |
| `web-app-openpost` | `encryption_key` | Upstream has a previous-keys procedure; a guided hook is possible later. |
| `web-app-openbao` | seal key, store AppRole ids | The seal already renders a `previous_key` pair, so a guided hook is possible later; the store's RoleID changes only together with the store, and its SecretID rotates itself. |
| `web-app-gitlab` | `db_key_base`, `active_record_encryption_key_derivation_salt` | One-way by upstream design; a leak is answered by restore and re-entry of CI variables, not by rotation. |
| `svc-net-wireguard` | `mesh_private_key` | Re-minted through the mesh CLI, then every peer of the mesh redeploys in one run. |

## Which credentials rotate 🧾

A credential rotates when its schema leaf names a generating `algorithm:`. The command refuses, with the reason, a credential that is pinned (`rotatable: false`), takes its value from `default:`, is supplied by an operator (`plain`), is generated as a key pair, is itself another credential's previous slot, shares its previous slot with another credential, or declares a negative `grace_days`. For a role that mounts secrets as files, `verify` also fails when a container started before its secret file last changed, because that container still reads the old file. In swarm mode such a role is refused unless it ships its own rotation tasks, since swarm keeps each secret as an immutable object. Role authors declare the rotation details as described in [layout.md](../contributing/design/role/services/layout.md).
