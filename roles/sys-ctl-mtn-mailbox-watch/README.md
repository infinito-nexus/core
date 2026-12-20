# Mailbox Watch

## Description

Gives every account of the users OU its mailbox address `<uid>@<DOMAIN_PRIMARY>` in `mail` within milliseconds of OpenLDAP storing it, so an account Keycloak creates at runtime carries its `email` claim at its first sign-in under the `mailbox` email policy of `web-app-keycloak`.

## Overview

[svc-db-openldap](../svc-db-openldap/README.md) installs this role on each of its hosts under the `mailbox` policy; the `syncprov` overlay the watch reads is loaded on its data backend by every deploy. Under the `external` policy it retires the role through [tasks/retire.yml](./tasks/retire.yml), which stops, disables and deletes the unit and its script. [files/python/script.py](./files/python/script.py) holds one RFC 4533 `refreshAndPersist` search open over the `ldapi` socket. The refresh reports every current account, then OpenLDAP pushes each added or changed one. The service seeds each account that has no `mail` with the same `mailbox_seed` logic the [RBAC sync](../sys-ctl-mtn-rbac-sync/README.md) timer runs; that timer stays the reconciler.

## Features

- **Follows the directory:** the service reads `config.json` and `mailbox.json` from `DIR_RBAC_SYNC` at every connect. It binds with the credentials the deploy wrote last, and waits while the mailbox layout is not applied.
- **Follows slapd:** a missing socket, a slapd restart or a closed connection ends the search. The service tries again after `MAILBOX_WATCH_RETRY_SECONDS`, so on a swarm node without slapd it waits until slapd moves there. It prints one `[mailbox] WAITING` line per new reason.
- **Restarts itself:** systemd restarts the unit `MAILBOX_WATCH_RESTART_SECONDS` after an unexpected exit.
- **Never overwrites:** an existing `mail` value is never changed, and an address the timer set first is reported as `SKIPPED`.
