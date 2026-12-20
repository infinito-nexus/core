# 130 - Workspace Usage Metering

## User Story

As the operator of the Infinito.Nexus store, I want every workspace to count the active people in the Keycloak of its deployed instance once a day through a read-only core template, so that the store bills user accounts from the monthly maximum of those counts while the customer manages their users directly in their own Keycloak and no store or platform credential can change an instance's users.

## Context (2026-11-14, IAM store round)

- 101, 123 and 125 (deleted, see Git history) let the store list, create and delete the users of a workspace's instance for the store's Users tab (`infinito-nexus/gui`, requirement 058).
- Members of a workspace and their rights already live in the platform realm: the organization `ws-<id>` and its role groups ([107](107-keycloak-organizations-workspace-roles-and-one-client-per-consumer.md)).
- A Users tab duplicates the instance's own Keycloak console and gives the store write access to every instance's users.

## Decisions (operator, 2026-11-14)

Binding; not reopened by this document.

1. **No user management through the store.** The customer manages the members of their workspace and their rights in the platform realm (107) and the users of their instance directly in the instance's Keycloak. 101, 123, 125 and the store's Users tab are dropped, their code and tests included.
2. **What is billed.** Once a day the template counts the active people of each instance: the enabled users of the instance's application realm, without service-account users and without the technical administrator of the `master` realm. The store bills the highest daily count of the month.
3. **A locked `usage` template.** `workspace apply` ([102](102-one-semaphore-runner-per-workspace.md)) creates one locked template `usage` per workspace project, locked like every core template ([103](103-semaphore-pin-task-jwt-and-locked-templates.md)), with a daily Semaphore schedule. `destroy` removes both. The template takes no survey and no argument; it counts every host of the workspace's inventory whose Keycloak turns the usage client on.
4. **An own read-only client.** `services.keycloak.usage_client.enabled` makes the deploy create a confidential client `usage` whose service account holds `view-users` of `realm-management` and nothing else; turning it off deletes the client. Its secret is `credentials.usage_client_secret`, an OpenBao reference in the workspace's tenant path ([106](106-infinito-deploy-reads-credentials-from-openbao.md) decision 2). It lives in the workspace's own tenant path, where the `deploy` that configures the client and the `usage` task read it with their own task tokens under the workspace's role ([105](105-openbao-task-jwt-auth-transit-tenant-kv-and-store-approle.md) decision 3); every task of the workspace already reads the instance's credentials, so a binding to the `usage` template alone would narrow nothing. The store writes it and never reads it back (105 decision 6), no other workspace reads it, and it never reaches an argument, the environment, a log or the task output. The instance's HTTPS port has to be a pair of `WORKSPACE_TARGETS` (102 decision 6).
5. **Core measures, the store bills.** The last output line of a `usage` task is one JSON object: `workspace`, `counted_at` (UTC, ISO 8601) and `hosts`, a list of `{host, realm, active_users}`. The store reads it like every task output, keeps each daily value in its own database and computes the monthly maximum. Core keeps no billing state.

## Self-signed workspaces (2026-12-15)

The `usage` task counts from the workspace runner (`playbook-usage.yml`, `connection: local`; `roles/web-app-keycloak/tasks/usage.yml`, `roles/web-app-keycloak/files/python/usage.py`). With `TLS_MODE` `self_signed`, as in every CI run of semaphore variant 15, it cannot count:

1. `usage.yml` hands `usage.py` `cafile: CA_TRUST_CERT_CONTAINER_SELFSIGNED` (`group_vars/all/02_tls.yml`), a path that exists only inside app containers, never on the runner; `usage.py` exits with `FileNotFoundError` before any network call.
2. The runner holds no copy of the target's own CA (on the target under `/etc/<domain>/ca/root-ca.crt`), and the workspace deploy has nowhere to record it for a later run: the tenant policy (`roles/web-app-openbao/templates/policies/tenant.hcl.j2`) grants only KV read and transit update, the workspace repository is a read-only checkout and the runner is a one-off tmpfs container.
3. The workspace egress (the `dst` rule of `roles/web-app-semaphore/templates/workspace/squid.conf.j2`, and `roles/web-app-semaphore/templates/workspace/hosts.j2` rendered at `workspace apply` from `WORKSPACE_TARGETS`) cannot map the per-deploy instance name `<label>.ws-<id>.<zone>` (the survey's `DNS_LABEL` in `roles/web-app-semaphore/files/shell/repository/deploy.sh`); in CI the lab's wildcard DNS resolves the Keycloak name to the manager and squid refuses it.
4. The `usage` run never receives the deploy's `DOMAIN_PRIMARY` (passed only as `-e` to the deploy), so `KEYCLOAK_URL` follows the inventory's `DOMAIN_PRIMARY` and would count the platform's Keycloak, not the workspace's.

With `letsencrypt` the `cafile` is empty and the count likely works. The defect dates from f15be15d (2026-11-15) and surfaced once 6c7825ff fixed the Playwright SNI error.

**CI status:** the `usage: counts the active people of the instance` spec of semaphore variant 15 is known-red until the criteria below are met (operator decision c21b057cb89ec371).

### Decisions (operator, 2026-12-16)

- **A. The store stages the target CA and `DOMAIN_PRIMARY` into the workspace.** They land as host variables of the target host in the workspace inventory (`devices.yml`), the file the store already commits: `DOMAIN_PRIMARY` (`<DNS_LABEL>.ws-<id>.<zone>`) in the commit the deploy's `INVENTORY_COMMIT` names, and `WORKSPACE_TARGET_CA` (PEM of the target's root CA) while `TLS_MODE` is `self_signed`. The [web-app-semaphore README](../../roles/web-app-semaphore/README.md) holds the contract. Refinement, reasoned: the first self-signed deploy of a fresh target mints that CA, so it cannot exist before that deploy. The workspace `deploy` therefore publishes it: `playbooks/workspace/target-ca.yml` ends the run with one line `WORKSPACE_TARGET_CA,<HOST>,<base64 PEM>` under `self_signed`, over the deploy's own pinned SSH session, so no new reach opens. The store reads that line from the deploy task's output through the Semaphore API and commits the CA after the first self-signed deploy, before the next `usage` run; the CI fixture does the same with `deployToSharedTarget(..., { stageTargetCa: true })`, which only the usage spec sets.
- **B. `usage.py` opens `CONNECT` through `EGRESS_PROXY` to the pinned target address, with the instance name as SNI and `Host`**, like `sharedTargetRequest` from 6c7825ff, through `pinned_connection` of `utils/tls/client.py`. The egress allowlist stays unchanged.

## Acceptance Criteria

### Removal

- [x] The directory client of 101, the `directory` template of 123 and the OpenBao binding of 125 are gone with their tasks, scripts, credentials, variants, specs and tests, and the three requirement files are deleted; no file outside `docs/requirements/` names `directory_client`, `directory_client_secret` or the `directory` template.
- [x] 102, 103, 105 and 107 no longer refer to 101, 123 or 125; where they named the directory operations, they name this requirement.

### Usage client

- [x] With the switch on, the deploy creates the client `usage` and grants its service account exactly `view-users`; a second deploy changes nothing; with the switch off, the deploy deletes it. A negative control that grants `manage-users` must fail (`test_the_usage_client_holds_view_users_only` and its control in `tests/unit/python/roles/web-app-keycloak/test_usage_client_tasks.py`).
- [ ] On a deployed instance, a client-credentials token of `usage` lists users and gets `403` on creating, changing and deleting a user and on `PUT /admin/realms/<realm>` (`usage client: reads users and changes nothing` in `roles/web-app-keycloak/files/playwright/test-usage-client.js`).

### Count

- [x] The count includes enabled users and skips disabled users, service-account users and the `master` realm administrator; a negative control that counts every user must fail (`test_the_count_is_active_people_only` and its control in `tests/unit/python/roles/web-app-keycloak/files/test_usage.py`).
- [x] The last output line has exactly `workspace`, `counted_at` and `hosts`, each host entry exactly `host`, `realm` and `active_users` (`test_usage_ends_with_its_result` in `tests/unit/python/roles/web-app-semaphore/files/test_usage_sh.py`).
- [x] Neither the task token nor the usage client secret appears in the stdout, stderr, argv or environment of a run, a refused run or a failed run; a control that prints the secret must fail (`test_usage_prints_no_secret` and its control in `test_usage_sh.py`).
- [ ] On an instance deployed to the shared target through the workspace's `deploy` template with the usage client on, the count equals its enabled people, rises by one after a probe user is created and falls back after the probe user is disabled (`usage: counts the active people of the instance` in `roles/web-app-semaphore/files/playwright/test-workspace-usage.js`).

### Template and schedule

- [ ] `workspace apply` creates exactly one locked `usage` template per workspace project with no survey and no argument, and one daily schedule for it; a second `apply` changes nothing and `destroy` removes both (`test_the_usage_template_is_fixed` and its control in `tests/unit/python/roles/web-app-semaphore/files/test_project.py`; `usage: apply schedules the daily count` in `test-workspace-usage.js`).
- [ ] A `usage` task reads `credentials.usage_client_secret` from its own workspace's tenant path, and a `usage` task of another workspace and the store's AppRole are refused on it (`usage login: a usage task reads only its own workspace's secret` in `roles/web-app-semaphore/files/playwright/test-workspace-logins.js`).
- [x] A `usage` task for a host whose inventory turns the usage client off reports that host with `active_users` null and makes no call to it (`test_a_host_without_the_usage_client_is_reported_unmeasured` in `test_usage_sh.py`).

### Self-signed workspaces

- [ ] On a self-signed workspace, `usage: counts the active people of the instance` in `test-workspace-usage.js` passes in compose and swarm, each on clearnet and Tor.
- [ ] The count targets the workspace's own Keycloak, not the platform's. Unit: a `DOMAIN_PRIMARY` outside `ws-<id>.<zone>` is refused before any call (`test_a_domain_primary_outside_the_workspace_is_refused_with_its_reason` and its control in `tests/unit/python/roles/web-app-keycloak/files/test_usage.py`); every call tunnels to the pinned address with the instance name as SNI and `Host` (`test_the_count_tunnels_to_the_pinned_address_with_the_instance_name` and its control); the live proof is the spec above.
- [x] The `usage` run opens no SSH connection, as the [web-app-semaphore README](../../roles/web-app-semaphore/README.md) designs it.
- [ ] With `letsencrypt` the `usage` run behaves as before.
- [ ] A failing count names its reason in the spec's error. Unit: a missing staged CA, a refused tunnel and a refused certificate each end with their reason on standard error (`test_a_self_signed_host_without_a_staged_ca_is_refused_with_its_reason`, `test_negative_control_a_tunnel_to_the_instance_name_is_refused_with_its_reason`, `test_negative_control_without_the_staged_ca_the_certificate_is_refused`).

### Documentation

- [x] The [web-app-semaphore README](../../roles/web-app-semaphore/README.md) documents the `usage` template, its schedule and its output line; the [web-app-keycloak README](../../roles/web-app-keycloak/README.md) documents the usage client switch.

## Tests

- `tests/unit/python/roles/web-app-keycloak/test_usage_client_tasks.py`: switch on and off, the single role grant, idempotency, the `manage-users` control.
- `tests/unit/python/roles/web-app-keycloak/files/test_usage.py`: the count rule and its control; the staged `DOMAIN_PRIMARY` and `WORKSPACE_TARGET_CA` guards and the pinned `CONNECT` tunnel with SNI, each with its control, against a fake egress proxy and a TLS fake Keycloak.
- `tests/unit/python/roles/web-app-semaphore/files/test_usage_sh.py`: the output line, no secret in any channel, the unmeasured host.
- `tests/unit/python/roles/web-app-semaphore/files/test_project.py`: the locked template and its schedule.
- `tests/integration/ansible/playbooks/test_target_ca.py`: the published root CA line under `self_signed`, none under `letsencrypt`, the unreadable case, and the ungated control.
- `tests/integration/roles/web-app-semaphore/files/test_deploy_sh.py`: a workspace deploy ends with the root CA play of its host, its control, and a failed play that keeps the deploy.
- Live: `test-usage-client.js`, `test-workspace-usage.js`, `test-workspace-logins.js`.

## Cross-linking

- Replaces: 101, 123 and 125 (deleted, see Git history).
- Builds on: [102](102-one-semaphore-runner-per-workspace.md), [103](103-semaphore-pin-task-jwt-and-locked-templates.md), [105](105-openbao-task-jwt-auth-transit-tenant-kv-and-store-approle.md), [106](106-infinito-deploy-reads-credentials-from-openbao.md), [107](107-keycloak-organizations-workspace-roles-and-one-client-per-consumer.md), [127](127-platform-deploy-fixture.md).
- Store side: `infinito-nexus/gui` requirement 058 drops its Users tab and bills from the `usage` output.
