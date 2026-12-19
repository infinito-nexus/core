# 059 - Wazuh Agent and Container Logs

## User Story

As a platform operator, I want every app's container logs, Docker events, host file changes, vulnerability findings and GitHub security events to reach Wazuh with their app identity, without silent loss, so that I can detect and investigate attacks on my Infinito.Nexus hosts.

Implementing PR: [infinito-nexus/core#1231](https://github.com/infinito-nexus/core/pull/1231).

## Acceptance Criteria

### A. Coverage

- [ ] Under normal load, 1,000 of 1,000 numbered events from an opted-in app arrive in the Wazuh archive, none missing and none duplicated.
- [ ] Every deploy sends an HTTP canary through each opted-in app's real log path, and the deploy fails if the matching alert does not reach the alert index in time.
- [ ] The manager host's agent collects the container logs of every app that renders a compose file by default; an app leaves only through `services.wazuh.enabled: false` with a documented `reason`. Pointer: `collected` in [wazuh_ruleset.py](../../plugins/lookup/wazuh_ruleset.py), [test_wazuh_ruleset.py](../../tests/unit/python/plugins/lookup/test_wazuh_ruleset.py), [test_wazuh_opt_out.py](../../tests/lint/ansible/services/test_wazuh_opt_out.py), [web-app-wazuh README](../../roles/web-app-wazuh/README.md#log-collection).
- [ ] Each app with an HTTP access log on stdout declares `services.wazuh.canary`.
- [ ] The deploy's per-app canary covers each app that declares `services.wazuh.canary`.
- [ ] Canary coverage in the [web-app-wazuh README](../../roles/web-app-wazuh/README.md) lists every role with a published local HTTP port, where its logs reach Wazuh (stdout, a file on a volume, a host path) and whether the canary covers it, with the reason when not; [canary-evidence.md](../../roles/web-app-wazuh/docs/canary-evidence.md) holds the image and source checks.

### B. App identity and context

- [ ] Every container logs to journald with its `application_id` as tag and the `DOCKER_LOG_LABEL` label. Pointer: [container_logging.py](../../plugins/lookup/container_logging.py).
- [ ] Every event carries its app tag as a decoded field, and identical message text from two tags stays two separate alerts.
- [ ] CI rejects a collected role whose tag is reserved or contains `systemd`, or whose entity, and so its decoder, another collected role shares. Pointer: `tag_errors` in [wazuh.py](../../utils/roles/applications/services/wazuh/__init__.py), [test_wazuh_tags.py](../../tests/lint/ansible/services/test_wazuh_tags.py).
- [ ] Docker lifecycle events (start, stop, die, exec) are attributed to their app through the compose project or swarm stack label, and health-check execs raise no alert.
- [ ] A live OOM kill is attributed to its app on a real host.
  - Open: proven by logtest only (block + 96 samples); the dev stack's nested Docker emits no `oom` event, so a real host must run it.

### C. Application log sources

- [ ] Pixelfed logs through stdout and stderr to journald with the tag `web-app-pixelfed`, and its access log keeps tokens and secrets out of the log.
- [ ] Keycloak's and the front proxy's container logs reach Wazuh, attributed to their own role's tag. Pointer: every role with a compose file is collected (`collected` in [wazuh_ruleset.py](../../plugins/lookup/wazuh_ruleset.py)), and both log through [container_logging.py](../../plugins/lookup/container_logging.py).
- [ ] Keycloak auth events and the front proxy's access lines raise their own rules, and a proxy line is attributed to the app of its vhost. Pointer: [keycloak rules.xml](../../roles/web-app-keycloak/files/wazuh/rules.xml), [openresty rules.xml](../../roles/svc-prx-openresty/files/wazuh/rules.xml), `$infinito_app` in [nginx_ssl_header.j2](../../roles/sys-front-tls/templates/nginx_ssl_header.j2) and [nginx.conf.j2](../../roles/sys-svc-webserver-core/templates/nginx.conf.j2), their samples.
  - Open: every vhost setting `$infinito_app` is not yet proven by a deploy.
- [ ] File-only apps log to a host path the agent reads. Pointer: `log_files` on a volume in `meta/volumes.yml`, [log_files.py](../../utils/roles/applications/services/wazuh/log_files.py), [wazuh_agent_log_files.py](../../roles/sys-svc-wazuh-agent/filter_plugins/wazuh_agent_log_files.py), [test_wazuh_log_files.py](../../tests/lint/ansible/services/test_wazuh_log_files.py).
  - Note: Decidim's `production.log` was dropped because Rails logs only to STDOUT there and never writes the file. The file users are the apps whose access log is a file (Nexus, Checkmk, Confluence, Jira, XWiki, Hermes, Pretix, Snipe-IT, FusionDirectory, OnlyOffice, Stalwart) and Discourse through `services.wazuh.host_log_files`. See [canary-evidence.md](../../roles/web-app-wazuh/docs/canary-evidence.md).
- [ ] No app's events reach Wazuh through both journald and a host log file.
- [ ] A log file the app does not rotate sets `log_rotate: true` and gets the agent's logrotate drop-in.

### D. Custom rules

- [ ] An app ships rules, an HTTP canary and secret probes only by opting in with a `rule_block`. Pointer: [web-app-wazuh README](../../roles/web-app-wazuh/README.md#log-collection).
- [ ] Each opted-in role ships its own decoders, rules and samples in its reserved rule-ID block, and CI rejects duplicate, out-of-block or unscoped rule IDs.
- [ ] The ruleset is tested before the manager restarts and rolled back on failure, and the base ruleset loads before every app's files.
- [ ] `wazuh-logtest` matches every sample to its rule ID.

### E. Enrollment and modes

- [ ] Agents are pre-registered with vault-generated keys, port 1515 is not published, and a second deploy with unchanged keys registers nothing.
- [ ] The installed agent version equals the manager version, and a newer agent fails the deploy before any change.
- [ ] On a host that runs the manager, the agent is installed after the manager and its pre-registration.
- [ ] The agent role deploys and passes on Debian, Arch Linux (source build with per-library dependency pins) and CentOS Stream 10.
- [ ] The agent works on multi-node swarm hosts: every node runs an agent with its own ID and key, so the canary and check I cover an app on any node. Pointer: [agents.py](../../utils/roles/applications/services/wazuh/agents.py), [test_wazuh_agents.py](../../tests/unit/python/utils/roles/applications/services/test_wazuh_agents.py), `WAZUH_AGENT_SWARM_NODE` in [vars/main.yml](../../roles/sys-svc-wazuh-agent/vars/main.yml), [test_manager_host_gate.py](../../tests/unit/python/roles/sys-svc-wazuh-agent/test_manager_host_gate.py).
- [ ] A deploy of `apps=web-app-wazuh,web-app-pixelfed variant=0` followed by the same deploy with `mode=update` passes `04_verify.yml`, the destructor canary, `web-app-wazuh/files/test/test.sh`, the Wazuh Playwright suite and every Pixelfed spec both times, and the second run's agent registration reports no change.

### F. Host file integrity

- [ ] A manual change to a monitored host path raises an FIM alert, with deploy start and end markers logged as context.
- [ ] User and process are reported through who-data where the kernel supports it reliably.
  - Open: who-data now switches on automatically only under BPF LSM, and stays in real time with a `whodata=unavailable reason=no-bpf-lsm` alert (rule 100130) elsewhere, proven on the VM (run `20261105T100402Z`). No test host runs BPF LSM, so the switched-on path and its handling of renames are unproven; a host with BPF LSM must run it. In kprobe mode, upstream wazuh/wazuh#37023 and #39708 still lose renames.

### G. Source integrity (GitHub, Gitea, GitLab)

- [ ] A signed GitHub webhook delivery for a force push raises its alert.
- [ ] A signed GitHub webhook delivery for a branch deletion raises its alert.
- [ ] A signed GitHub webhook delivery for a workflow change raises its alert.
- [ ] A signed GitHub webhook delivery for a branch protection change raises its alert.
- [ ] A signed GitHub webhook delivery for a ruleset change raises its alert.
- [ ] A signed GitHub webhook delivery for a new collaborator raises its alert.
- [ ] A signed GitHub webhook delivery for a new org member raises its alert.
- [ ] A signed GitHub webhook delivery for a new deploy key raises its alert.
- [ ] A signed GitHub webhook delivery for a secret-scanning alert raises its alert.
- [ ] A signed GitHub webhook delivery for a Dependabot alert raises its alert.
- [ ] An unsigned GitHub webhook delivery is rejected and alerted.
- [ ] A replayed GitHub webhook delivery is rejected and alerted.
- [ ] An oversized GitHub webhook delivery is rejected and alerted.
- [ ] A malformed GitHub webhook delivery is rejected and alerted.
- [ ] A push to a default branch without a merged pull request raises an alert.
- [ ] An hourly check reports drift of the GitHub settings against a reviewed expected state, and a failed check is its own alert, never "no drift".
- [ ] On hosts with a git checkout, a local change, a commit not on main or a commit GitHub does not verify raises an alert.
- [ ] Production hosts without a checkout record the deployed commit and are checked the same way. Pointer: the record tasks in [00_core.yml](../../roles/sys-ctl-hlth-deployed-code/tasks/00_core.yml), `check_record` in [script.py](../../roles/sys-ctl-hlth-deployed-code/files/python/script.py), `TestDeployedRecord` in [test_script.py](../../tests/unit/python/roles/sys-ctl-hlth-deployed-code/files/test_script.py).
- [ ] The org webhook and both read-only bot tokens are set up on GitHub, and the expected state is generated with `--print-current` and reviewed.
  - Open: GitHub organization setup by its owner, not code.
- [ ] Signed Gitea webhook deliveries (`X-Gitea-Signature`) for pushes and branch deletions to a default branch raise their alert; unsigned and wrongly signed deliveries are rejected and alerted.
  - Open: proven against a local stub in the CLI test (VM run `20261105T093417Z`); the live proof against `web-app-gitea` runs only in the Wazuh CI variant, which does not exist yet.
- [ ] Signed GitLab webhook deliveries (signing token, `webhook-signature`, GitLab 19.0 or later) for pushes and branch deletions to a default branch raise their alert; a delivery carrying only `X-Gitlab-Token`, a wrong signature and a stale timestamp are rejected and alerted.
  - Open: proven against a local stub (run `20261105T093417Z`); the live proof against `web-app-gitlab` (v19.5.3) is CI only, as for Gitea.
- [ ] A push to a Gitea or GitLab default branch without a merged pull or merge request raises an alert.
  - Open: proven against a stub (run `20261105T093417Z`); the live proof is CI only.
- [ ] The hourly settings check covers Gitea and GitLab organizations or groups and repositories against a reviewed expected state; a failed check is its own alert, and a setting the provider cannot report raises an unsupported alert instead of passing.
  - Open: the adapters and the unsupported alert are proven against a stub (run `20261105T085911Z`, rule 100164). An inventory cannot yet configure a Gitea or GitLab expected state for the timer, and the live proof is CI only.
- [ ] The deployed code check verifies checkouts whose origin is Gitea or GitLab through that provider's commit-signature API.
  - Open: proven against a stub (run `20261105T080622Z`); the live proof is CI only.
- [ ] The provider is chosen per checkout and per webhook path in config; adding a provider takes one adapter and its tests, with no change to the shared core, the rules or the logged fields. Pointer: `provider()` registry in [git/core.py](../../roles/sys-ctl-hlth-git-settings/files/python/git/core.py), one adapter each with its test, e.g. [test_gitea.py](../../tests/unit/python/roles/sys-ctl-hlth-git-settings/files/git/test_gitea.py).

### H. OWASP coverage

- [ ] Each OWASP Top 10:2025 category with a detectable signal maps to a rule or module, with a logtest sample and an owasp group tag. Pointer: [owasp.yml](../../roles/web-app-wazuh/files/wazuh/owasp.yml), [owasp.py](../../utils/roles/applications/services/wazuh/owasp.py), [test_wazuh_owasp.py](../../tests/lint/ansible/services/test_wazuh_owasp.py).

### I. Secrets

- [ ] The synthetic credentials of an app's own secret probes never appear in alerts, archives or indexed documents; Pixelfed's probes cover passwords, bearer tokens, API keys, reset and confirm tokens and the Referer. Pointer: check I in [test.sh](../../roles/web-app-wazuh/files/test/test.sh), [secret_probes.yml](../../roles/web-app-pixelfed/files/wazuh/secret_probes.yml).

### J. Per-app switch

- [ ] Only collected tags are forwarded, also after container recreation, and Wazuh's own containers are not re-ingested.

### K. Reliability

- [ ] Bursts of 20,000 and 80,000 events arrive complete with the agent buffer at Wazuh's maximum (queue 100,000, 1,000 events per second).
- [ ] Manager outages of 5 and 15 minutes lose no events, because the log collector is frozen while the agent is offline and resumes from its journal position.
- [ ] An agent restart, also while frozen, loses no events.
- [ ] An agent outage raises an alert from a health check outside Wazuh, and app errors in journald do not fail the host journal check.

### L. Disaster recovery

- [ ] After backup, teardown of all Wazuh volumes and restore, the same set of vulnerability findings comes back and the agent reconnects with its old key; the procedure and its recovery time are documented.
- [ ] The dashboard never shows a clean host while recovery is still running: `services.console.recovery` keeps it down for the whole restore. Pointer: the dashboard block of [compose.yml.j2](../../roles/web-app-wazuh/templates/compose.yml.j2), the recovery task in [00_core.yml](../../roles/web-app-wazuh/tasks/00_core.yml), [test_dashboard_recovery.py](../../tests/unit/python/roles/web-app-wazuh/test_dashboard_recovery.py).

### M. Regression

- [ ] On this branch, `make compose-deploy apps=web-app-xwiki variant=0` followed by `make compose-playwright role=web-app-xwiki` passes the `biber` and `administrator` persona specs.
- [ ] On this branch, `make compose-deploy apps=web-app-xwiki variant=2` followed by `make compose-playwright role=web-app-xwiki` passes the `biber` and `administrator` persona specs.
- [ ] Deploying `apps=web-app-matomo` on `main` and on this branch, the diff of `/opt/compose/matomo/compose.yml` shows only the `application_id` tag and the `DOCKER_LOG_LABEL` label on every service.
- [ ] The manual CI cycle of the PR on `infinito-nexus/core` passes, including the Pixelfed swarm job (Pixelfed now loads Wazuh) and the webhook job.
