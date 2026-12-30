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
- The timer `web-app-wazuh` checks every certificate once a day and raises the alarm of a failed service when one ends within `certs_generator.report.days`.

The first deploy with this script replaces certificates of an older deploy, because no key of their authority was kept.

## Agent port

The manager answers agents and enrolments on one HTTPS port, `services.wazuh.ports.public.api`. [nftables.conf.j2](./templates/nftables.conf.j2) drops every packet to it that does not come from the stack host itself or from an address of a host of the inventory. The addresses are the ones the stack host resolves for each inventory host, plus their mesh addresses. A deploy of this role writes the list anew. So does a deploy that joins an agent of a host which is not on it yet, such as one with `--limit`, but not a deploy whose list of applications leaves Wazuh out. A host that leaves through another address needs the mesh.

The rules come with [svc-net-firewall](../svc-net-firewall/README.md), which replaces the main ruleset of the host (`/etc/nftables.conf`, on RedHat `/etc/sysconfig/nftables.conf`) and keeps a copy beside it. The host loads the new file at its next boot. Move rules of your own out of that file into a file `/etc/nftables.d/<name>.conf` before you deploy, or the host starts without them.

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
