# Wazuh

## Description

[Wazuh](https://wazuh.com/) is an open-source SIEM and XDR platform providing security monitoring, log analysis, intrusion and vulnerability detection, and compliance support.

## Overview

This role deploys the single-node Wazuh stack (`wazuh.manager`, `wazuh.indexer`, `wazuh.dashboard`) with Docker Compose or Docker Swarm.
The role issues the internal TLS material itself, see [Certificates](#certificates).
The indexer is the stack's own datastore and holds the OpenSearch security configuration, so the role needs no shared database.
Each image resolves its own accounts on its first start from the passwords in its env file; the role then loads the authentication config with `securityadmin.sh` and writes its RBAC roles and role mappings through the indexer's security API.
The images keep those first passwords afterwards. After a credentials reset the role applies the new indexer passwords of `admin`, `kibanaserver` and `wazuh-manager` with the image's `password-tool.sh`, and the dashboard and manager entrypoints write them into their keystores on every start.
The Wazuh API passwords (`manager_api_password`, `wazuh_wui_password`) live in the manager's Wazuh API user database; the role checks both against the inventory on every deploy and, where login fails, writes the inventory password into that database and revokes the account's tokens.
Credential values longer than 48 characters are rejected by the secret schema, because the role uses only the first 48 characters plus a fixed policy suffix.
The agents of the hosts come from [sys-svc-wazuh-agent](../sys-svc-wazuh-agent/README.md), see [Agent port](#agent-port).
The manager's detection content (`/var/wazuh-manager/data`, volume `wazuh5_manager_data`) is deliberately not backed up.
The manager downloads it again from the indexer after a restore, which takes a few minutes.
The vulnerability feed and its download position (`/var/wazuh-manager/queue/vd`, volume `wazuh5_manager_vd`) stay out of backups for the same reason: they take more than 10 GB, and the manager loads the feed again when both are missing.
The feed a 4.x manager left behind (volume `wazuh_manager_vd`) is not backed up either.

## Features

- **Single-node Wazuh stack:** Manager, indexer, and dashboard at the versions pinned in [services.yml](./meta/services.yml).
- **Native OIDC login:** The dashboard signs users in against Keycloak's discovery endpoint, without an oauth2-proxy sidecar.
- **LDAP authorization:** LDAP group membership adds `backend_roles` to an already authenticated user and is never used to verify a password.
- **Three-tier RBAC:** Administrator, Security Analyst, and Read-only Auditor, declared in [rbac.yml](./meta/rbac.yml) and mapped onto OpenSearch security roles.
- **Wazuh API roles:** Security rules map the Administrator groups onto the Wazuh API `administrator` role and the Security Analyst and Read-only Auditor groups onto the API `readonly` role, so the dashboard's run_as requests carry the matching API permissions.
- **Generated credentials:** Every service account password and the manager cluster key come from [secrets.yml](./meta/secrets.yml).

## Certificates

[certs-entrypoint.sh](./files/shell/certs-entrypoint.sh) runs in the `wazuh-certs-generator` image before the stack starts, on every deploy, in compose and in swarm. It uses only the image's `openssl` and downloads nothing.

- The certificate authority and its key stay in `<instance dir>/certs` on the stack host. Only root reads the key.
- A certificate is replaced when it is missing, when its names changed, when its key or the authority does not match, or when it ends within `certs_generator.renewal_days`. Its authority stays the same, so the agents keep their trust.
- The authority is renewed under its old key before it could end earlier than a certificate it signs.
- The deploy restarts the stack after a replacement, also a running swarm stack. It does so on the next run when a deploy stopped in between.
- The timer `web-app-wazuh` checks every certificate once a day and raises the alarm of a failed service when one ends within `certs_generator.report.days`. The same timer looks for the [test finding](#messages).

The first deploy with this script replaces certificates of an older deploy, because no key of their authority was kept.

## Agent port

The manager answers agents and enrolments on one HTTPS port, `services.wazuh.ports.public.api`. [nftables.conf.j2](./templates/nftables.conf.j2) drops every packet to it that does not come from the stack host itself or from an address of a host of the inventory. The addresses are the ones the stack host resolves for each inventory host, plus their mesh addresses. A deploy of this role writes the list anew. So does a deploy that joins an agent of a host which is not on it yet, such as one with `--limit`, but not a deploy whose list of applications leaves Wazuh out. A host that leaves through another address needs the mesh.

The rules come with [svc-net-firewall](../svc-net-firewall/README.md), which replaces the main ruleset of the host (`/etc/nftables.conf`, on RedHat `/etc/sysconfig/nftables.conf`) and keeps a copy beside it. The host loads the new file at its next boot. Move rules of your own out of that file into a file `/etc/nftables.d/<name>.conf` before you deploy, or the host starts without them.

## Lines of the applications

The agents send every line with the name of its application, see [Lines of the applications](../sys-svc-wazuh-agent/README.md#lines-of-the-applications). [application.yml](./files/wazuh/decoders/application.yml) decodes them, and every rule, dashboard and document filter reads the same fields:

| Field | Value |
|---|---|
| `service.name` | The application |
| `process.name` | The tag the line stands under in the journal. For a request it is `svc-prx-openresty` |
| `event.action` | What happened: the attack class of a request such as `sqli`, `sign-in`, or a report about a container such as `container-shell` |
| `event.outcome` | `success` or `failure` of a sign-in |
| `event.start` | The time of the line in the journal |
| `source.ip` | The address of the visitor |
| `source.address` | What counts as one visitor: the address, or its /64 network for IPv6 |
| `container.name`, `container.image.name`, `vulnerability.id` | What a report about a container is about |
| `message` | The redacted line |

The deploy hands the content in `files/wazuh` of every deployed role to the Content Manager of the indexer with [content.py](./files/python/content.py). It fills the space `draft`, promotes to `test`, runs every line of each `samples.yml` through the Engine there, and promotes to `custom` only when each sample ends in the fields it names and finds the rules it names, no others. When a decoder or sample is wrong, the deploy fails and names it, and the content from before stays in use. The deploy changes and removes only content that carries the author `services.manager.content.author`.

A deploy with new content cannot promote it while you have a change of your own in the space `draft` or `test` that the next space does not have. The deploy then fails and names it. Promote it or take it back, and deploy again.

## Rules, monitors and pages

A rule turns one line into a finding. A monitor counts lines and raises one alert per application and visitor or container. The shared ones in `files/wazuh/` cover every application, so a role adds something only when its application writes lines of its own. It then has a folder `files/wazuh/` like the one of [web-app-pixelfed](../web-app-pixelfed/README.md):

| Path | Content |
|---|---|
| `integration.yml` | Title, category and description of an integration several roles share. Without it the role adds to `infinito-applications` |
| `decoders/<name>.yml` | An Engine decoder below `decoder/infinito-application/0` that reads the lines of the application |
| `rules/<name>.yml` | A Sigma rule. From the level `medium` up its title begins with `{{ service.name }}: `. The name may hold a folder, such as `container/shell` |
| `monitors.yml` | What is counted (`where`), per which fields (`per`, first `service.name`), how often (`count`) and within how many `minutes` |
| `runbooks/<name>.md` | The page of a rule from the level `medium` up or of a monitor: meaning, urgency, three checks, how to stop it, known false alarms |
| `samples.yml` | Lines, the fields they have to end in and the titles of the rules they have to find |
| `../../locale/wazuh.yml` | The texts of the messages, see [Messages](#messages) |

`services.manager.content` limits how many rules and monitors each integration may bring. The deploy raises `plugins.alerting.monitor.max_monitors` to that number and the monitors of others on top, never lowers it, and leaves every other limit of Wazuh as it is. A monitor counts by the time a line was written, so the clock of every host has to be right. [owasp.yml](./files/wazuh/owasp.yml) maps the OWASP Top 10:2025 to the rules. A lint checks the titles, pages, limits and the map.

In an alert the fields a monitor counts by stand in `agg_alert_content.bucket.key` with `_` instead of the dot, for example `service_name`.

## Messages

A finding of the level high or critical is told to a person. `services.manager.messages` in [services.yml](./meta/services.yml) holds the settings.

| On the host | Who tells it | Receivers |
|---|---|---|
| [web-app-prometheus](../web-app-prometheus/README.md#messages) | Its Alertmanager. The indexer hands the findings over by webhook | Mail and Telegram, each in its own language |
| No Prometheus, but a mail server | The indexer itself | Mail to the administrator, in the language `services.manager.messages.language` |
| Neither | Nobody. The deploy stays green | |

A message names the application, what happened, since when, how often, on which host, what to do next and a link to the findings. It never holds a line of a log. Only a mail to a mailbox on the instance names the source: its mail provider runs there and the address is one of `DOMAIN_PRIMARY`. The deploy does not see a forward, so a mailbox on the instance that forwards its mail elsewhere passes the source on. A mail to any other address and a Telegram message hold no address of a visitor, the link leads to it. Equal findings of one application on one host become one message with their number. What a monitor counts, such as wrong passwords, becomes one message per application, even when the lines come from several hosts. `services.manager.messages.named` limits how many hosts and sources it names.

Without Prometheus several different findings in the same minute give one mail each, and each of them lists all. A mail waits one round, so it knows every equal finding of the same minute.

The texts stand in `locale/wazuh.yml` of the role that brings the rule: `<name of the rule or monitor>.what` and `<name>.next`. A lint fails when one is missing or left over. A finding of a rule that is in no role is told in general words.

A webhook of Wazuh reaches no private address by default. The deploy opens the one address of the Alertmanager, every other one stays refused.

### Exceptions

An exception stops the messages of one rule for one application until a day. The finding itself stays in Wazuh.

```yaml
applications:
  web-app-wazuh:
    services:
      manager:
        messages:
          exceptions:
            - rule: container/shell
              application: web-app-gitea
              reason: The vendor opens a shell at every start
              owner: Ada
              until: 2027-02-28
```

The deploy refuses an exception that lacks one of these, names a rule nobody is told about or an application that is no role. The day after `until` the messages come again, without a deploy.

### Deploys

`services.manager.messages.expected` lists the findings a deploy raises by itself, such as a container that restarts often. The Alertmanager keeps them back while a deploy runs on any host, and for `services.alertmanager.messages.deploy_minutes` after it. Without Prometheus nothing keeps them back. An attack or a guessed password during a deploy is told as always.

### Test finding

Once a day the timer `web-app-wazuh` sends a harmless attack to the address of Wazuh and waits for its finding. When it does not come within `services.manager.messages.test.seconds`, the service fails, and [sys-ctl-alm-compose](../sys-ctl-alm-compose/README.md) tells that Wazuh does not work. Without an agent on the host of the manager nothing can find the attack, so the timer then checks the certificates only. A deploy with `DEBUG` runs the check once, after the agents have joined. The finding has the level medium, so nobody gets a message about it.

## Proof in CI

A rule is only worth something while the image still logs what the rule reads. CI therefore records the lines of every deploy and lets Wazuh read them:

1. At the end of each deploy job [record.sh](../../scripts/tests/deploy/utils/wazuh/record.sh) sends every application of the host a normal request, an attack and a wrong password, opens a shell in its container and names one weakness of its image. The answers in the journal, redacted as the agent sends them, are the artifact `wazuh-lines-*` of the job.
2. [rules.sh](../../scripts/tests/wazuh/rules.sh) loads the content of all roles into one indexer without a deploy. Every sample and every recorded line has to be read as it is named. A line of another format fails the job, which names the application. [messages.sh](../../scripts/tests/wazuh/messages.sh) then puts an Alertmanager beside the same indexer and stand-ins for Telegram and the mail server, and fails when a finding is not told within five minutes, is told twice or says too much.
3. A deploy that holds Wazuh fails when Wazuh indexed no finding of the application under test. Its log names each application with its finding.
4. The artifact `wazuh-proof` holds `proven-tiers.md`: per role the target tier, the tier CI proved, what is not proven and the job that proved the rest.

| Word | Meaning |
|---|---|
| `line` | The application logged the probe |
| `missing` | The probe could not be raised, for example because the sign-in form needs a script |
| `unread` | The probe was raised, but no line says so. This fails once an earlier run on `main` proved the same probe |
| `not proven` | Nobody saw it yet. It is never counted as passed |

A role that CI does not deploy because of its [lifecycle](../../docs/contributing/design/role/services/lifecycle.md) keeps its target tier and stays `not proven`. Every rule needs a line in `samples.yml` it finds and one it reads and must not find.

To try the content of the roles against an indexer that runs already, for example with the settings of [opensearch.yml](../../tests/utils/wazuh/opensearch.yml):

```bash
python3 -m utils.tests.wazuh.rules --url http://127.0.0.1:9200 --lines /tmp/wazuh-lines --ledger /tmp/ledger.json --out /tmp/wazuh-proof
```

## Auth flow

```mermaid
sequenceDiagram
    actor U as Browser (biber)
    participant D as wazuh.dashboard
    participant I as wazuh.indexer (OpenSearch Security)
    participant K as Keycloak
    participant L as LDAP (authz only)

    U->>D: GET / (no session)
    D->>I: forward request
    Note over I: basic_internal_auth_domain, order 0<br/>no Authorization header, falls through
    Note over I: openid_auth_domain, order 1, challenge true
    I-->>D: 401, redirect to Keycloak
    D-->>U: redirect to Keycloak login
    U->>K: submit credentials
    K-->>U: redirect back with auth code
    U->>D: callback with auth code
    D->>K: exchange code for tokens
    K-->>D: id_token, groups claim, full.path=true
    D->>I: authenticated request, bearer token
    Note over I: subject_key=preferred_username<br/>roles_key=groups maps to backend_roles
    I->>L: enrich backend_roles via ldap_authz_domain<br/>CN lookup, skips admin and kibanaserver
    L-->>I: additional backend_roles, if matched
    Note over I: the role mappings map backend_roles<br/>to all_access, security_analyst, or readonly_auditor
    I-->>D: authorized response
    D-->>U: authenticated dashboard, RBAC-scoped
```

The internal `admin`, `kibanaserver` and `wazuh-manager` service accounts authenticate with HTTP basic auth against the indexer's internal users and bypass OIDC and LDAP.
With `sso` disabled, the platform administrator signs in with HTTP basic auth as an internal user the role creates.

## Login methods

Each mode offers exactly one sign-in entry, so [services.yml](./meta/services.yml) marks the `sso` key with `# nocheck: login-methods` (see [Login Methods](../../docs/contributing/design/iam/login.md)) instead of declaring `services.wazuh.login.method`:

- With `sso` on, `opensearch_security.auth.type: "openid"` in [opensearch_dashboards.yml.j2](./templates/opensearch_dashboards.yml.j2) sends every visitor to Keycloak; the dashboard renders no form.
- With `sso` off, the dashboard keeps its default basic-auth form for the internal accounts and the platform administrator.
- The `ldap` service only adds `backend_roles` (`ldap_authz_domain`) and never verifies a password, so the stack has no LDAP sign-in.

Break-glass access while `sso` is on runs over HTTP basic auth against the indexer's `basic_internal_auth_domain` (order 0, `challenge: false`) with the internal `admin` account, for example `curl --cacert <instance dir>/certs/root-ca.pem --connect-to ::<DOCKER_BIND_HOST>: -u admin https://<services.indexer.name>:<services.indexer.ports.local.http>/_plugins/_security/authinfo`, which checks the certificate and asks for the password. The password is the first 48 characters of `indexer_admin_password` with the suffix of [secrets.yml](./meta/secrets.yml) behind them, see `WAZUH_PASSWORD_POLICY_SUFFIX`. The indexer port is published on `DOCKER_BIND_HOST` only, so this path runs from the host, not from a browser.

## RBAC

| Role | OpenSearch role | `backend_roles` (OIDC) | `backend_roles` (LDAP) |
|---|---|---|---|
| Administrator | `all_access` | `/roles/web-app-wazuh/administrator` | `web-app-wazuh-administrator` |
| Security Analyst | `security_analyst` | `/roles/web-app-wazuh/security-analyst` | `web-app-wazuh-security-analyst` |
| Read-only Auditor | `readonly_auditor` | `/roles/web-app-wazuh/readonly-auditor` | `web-app-wazuh-readonly-auditor` |

- Grant a role by adding the user to the matching Keycloak group or LDAP group.
- A group change applies on the user's next request, because the indexer's auth cache is disabled.
- Only Administrators reach the OpenSearch Dashboards Security app.
- Read-only Auditors stay read-only through their index and tenant permissions, not through the Security plugin's read-only mode: that mode makes every app outside its allowlist inaccessible, including `/app/wz-home`.
- Read-only Auditors see findings and events without the line of the log, without user names and without the title of a rule, which can hold a name. The last part of an IPv4 address and all but the first two groups of an IPv6 address are masked. Administrators and Security Analysts see them in full. Changed files and the accounts, processes and ports of a host stay hidden from Read-only Auditors.
- A page that searches several indices at once shows each role only the ones it may read, without an error about the others.
- Every role lands on the Wazuh overview, `/app/wz-home`, after login. Wazuh 5.0 has no `/app/home`.

## Removing the hidden feed of an earlier 5.0 deploy

A host that ran Wazuh 5.0 before the volume `wazuh5_manager_vd` existed keeps its old vulnerability feed inside `wazuh5_manager_queue`, hidden below the new mount and still part of every backup.
After the deploy that adds the volume, delete that copy once on the host that runs the manager:

```bash
docker run --rm --entrypoint find -v wazuh5_manager_queue:/queue wazuh/wazuh-manager:5.0.0 /queue/vd -mindepth 1 -delete
```

The running manager does not use this copy.

## Upgrading from Wazuh 4.x

Wazuh 5 cannot be upgraded in place: the manager moved from `/var/ossec` to `/var/wazuh-manager` and `/etc/wazuh-manager`, reads a new configuration format and speaks a new agent protocol, and the 5.0 indexer does not read the 4.x indices.
The role therefore deploys 5.0 on new volumes (`wazuh5_*`) and leaves the 4.x volumes (`wazuh_*`) untouched.
On a host that runs the 4.x stack:

1. To keep the 4.x alerts, take a snapshot of `wazuh-alerts-4.x-*` from the 4.x indexer before the upgrade, as the upstream [migration guide](https://github.com/wazuh/wazuh-docker/blob/v5.0.0/docs/ref/migration.md#historical-data) describes.
2. Agents enrolled by hand against a 4.x manager keep their identity only through `wazuh-migrate-identity.py export`, which reads the stopped 4.x manager's volumes. Run it now, as the upstream guide describes; agents not carried over have to be enrolled again with a 5.0 enrollment token. Hosts of the inventory get theirs from [sys-svc-wazuh-agent](../sys-svc-wazuh-agent/README.md).
3. The 5.0 certificate generator replaces the files in the instance's `certs` directory, which the 4.x stack mounts too. If you may have to roll back to 4.x, copy that directory (`<instance dir>/certs`) somewhere safe now and put it back before restarting the 4.x stack. In swarm mode, the deploy does both itself: it copies the directory to `<instance dir>/certs-<4.x version>` and takes the running 4.x stack down before it issues the 5.0 certificates; the 4.x volumes stay. A stack without the marker `<instance dir>/certs.complete` is refused instead: remove it first (`docker stack rm <stack>`).
4. Deploy. The 5.0 stack starts empty, and every account is created again from the inventory's credentials.
5. Import the exported identities with `wazuh-migrate-identity.py import` and restore the alert snapshot (see below).
6. Delete the 4.x volumes (`wazuh_manager_*`, `wazuh_indexer_data`, `wazuh_dashboard_*`) only after `wazuh-migrate-identity.py check` reports "The target matches the bundle." and the restored indices answer.

### Restoring the alert snapshot

In compose mode, follow the upstream guide. In swarm mode, the compose override does not reach the indexer service; add the snapshot folder and `path.repo` to the running service instead:

```bash
docker service update \
  --mount-add type=bind,source=<snapshot dir>,target=/mnt/snapshots,readonly \
  --env-add path.repo=/mnt/snapshots \
  <stack>_indexer
```

The snapshot folder must exist on the node that runs the indexer. Then register the repository and restore `alerts-4x` with the upstream guide's `_snapshot` calls against the 5.0 indexer, and check that `GET _cat/indices/wazuh-alerts-4.x-*` lists the restored indices. The next deploy removes the mount and the setting again.

## LDAP coverage

No Playwright scenario gates on `ldap`, and [services.yml](./meta/services.yml) exempts the flag from the Playwright service-flag check. The indexer configures LDAP only as `ldap_authz_domain`, which adds `backend_roles` to a user Keycloak or the indexer's internal users already authenticated, so the stack has no LDAP-bind login to drive: with `sso` on every directory account signs in through Keycloak, which [tests/e2e/playwright/test-rbac-roles.js](./tests/e2e/playwright/test-rbac-roles.js) covers, and with `sso` off only the internal accounts and the platform administrator can sign in.

## Developer Notes

Variant matrix: [variants.yml](./meta/variants.yml). Service flags and image pins: [services.yml](./meta/services.yml). Credentials: [secrets.yml](./meta/secrets.yml). RBAC roles: [rbac.yml](./meta/rbac.yml).

## Biber coverage

No `biber:` assertion pins the application role that [`meta/rbac.yml`](./meta/rbac.yml) offers biber: none checks a role-scoped element or the absence of an admin-scoped one, so the scenarios prove the non-admin sign-in but not the role it maps to. A follow-up tightens them.

## Further Resources

- [Wazuh Official Website](https://wazuh.com/)
- [Wazuh Documentation](https://documentation.wazuh.com/current/)
- [wazuh-docker GitHub](https://github.com/wazuh/wazuh-docker)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/3LsSm8JzVMq6n9iHGwMLUc)
