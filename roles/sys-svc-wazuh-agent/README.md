# Wazuh Agent

## Description

Host-level [Wazuh](https://wazuh.com/) agent that joins the hosts of the inventory to the manager of [web-app-wazuh](../web-app-wazuh/README.md). Every host gets one but the pure workstations, which have a desktop role and no web role, and the hosts with Arch Linux, for which the vendor has no package.

## Overview

`tasks/stages/03_destructor.yml` includes the role in compose and in swarm, an empty swarm worker included. Only the CLI tests that need a finished deploy run after it. A host that cannot join stops no other host: the others get their agent, and the deploy ends red and names the one. Without a host in the `web-app-wazuh` group no task of the role runs.

The role installs the vendor's signed package at the version of the manager, enrols the host, and ends only when the manager lists the host as active. A host the manager does not admit to its agent port yet, such as one that a deploy with `--limit` adds, is admitted first.

| Deploy | What happens to the agent |
|---|---|
| All applications, or a list with `web-app-wazuh` | It is brought into the wanted state and checked |
| A list without `web-app-wazuh` | It stays as it is and is checked |
| The operator paused Wazuh | It stays as it is, and a warning names the host |
| A host with Arch Linux | None is installed, and a warning names the host |

The check asks the manager. When it does not list the host as active, the deploy fails and names the host.

After you add Wazuh to the inventory, or upgrade to the first release with this role, deploy Wazuh once before you deploy with a list that leaves it out. Until then no host has an agent, and the check of such a deploy fails on every host.

The agent reports the host as active and nothing more yet: [ossec.conf.j2](./templates/ossec.conf.j2) names no log source, and the file and rootkit checks are off. [monitoring.md](../../docs/security/monitoring.md) lists how far Wazuh is meant to watch each application.

## Features

- **Signed package:** [packages.yml](./meta/packages.yml) names the package source of the vendor and the fingerprint of its key. A key file with any other key stops the install.
- **One key per host:** the manager mints a token that one enrolment can spend and that ends after `token_ttl`. The host spends it on a random key, which neither the deploy nor another host sees. No host holds a value another key can be computed from.
- **Settings of the manager:** the agent port is the one set for the host of the manager. The version, the container name and the API port of the manager are read from the settings of the host that gets the agent, so set them for all hosts and not for the manager's host alone.
- **Checked manager:** the token carries the certificate authority of the manager, and the agent refuses a manager that this authority did not sign or that answers under another name.
- **Repair:** a host is enrolled again when it has no key, when the manager no longer lists it or lists a second agent under its name, when the authority of the manager was renewed or its address changed, or when `key_revision` changed.
- **No remote control:** active response, remote upgrade, the shared configuration of the manager and every remote command are off. The agent of the vendor still stores the files of its group in `etc/shared`, but no part of it reads them.

## Settings

The settings stand under `svc-wazuh-agent` in [services.yml](./meta/services.yml).

| Setting | Meaning |
|---|---|
| `state` | `present` installs the agent. `absent` removes the package, its source, unit, user, group and directory, and takes the host off the list of the manager. Any other value stops the deploy and names the host |
| `key_revision` | A higher number gives every host a new key in one deploy |
| `token_ttl` | Time a host has to spend its enrolment token |
| `wait` | Tries and seconds between them, for the manager to answer and for the agent to become active |
| `allow_downgrade` | `true` lets a deploy install an older version than the host has. Set it together with the older version of the manager and take it back afterwards |

Set `state` to `absent` and deploy before you take Wazuh out of the inventory. Without Wazuh in the inventory the role no longer runs, so it cannot remove anything.

## Address of the Manager

The agent dials the mesh address of the manager when both hosts share a WireGuard mesh, and the inventory name of the manager otherwise. Every host has to resolve that name; an `ansible_host` of the manager does not replace it. The other way round, the host of the manager has to resolve the `ansible_host` or the name of every host, or the deploy ends red and names the host.

In swarm the manager runs on the stack host. In compose a host with its own Wazuh is its own manager, and every other host joins the first host of the `web-app-wazuh` group.

## Further Resources

- [Wazuh agent enrolment](https://github.com/wazuh/wazuh/blob/v5.0.0/docs/ref/modules/client/README.md#enrolling-or-re-pointing-an-agent)
- [Wazuh agent settings](https://github.com/wazuh/wazuh/blob/v5.0.0/docs/ref/modules/client/configuration.md)
