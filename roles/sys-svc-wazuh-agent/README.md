# Wazuh Agent

## Description

Host-level [Wazuh](https://wazuh.com/) agent that joins the hosts of the inventory to the manager of [web-app-wazuh](../web-app-wazuh/README.md). Every host gets one but the pure workstations, which have a desktop role and no web role, and the hosts with Arch Linux, for which the vendor has no package.

## Overview

`tasks/stages/03_destructor.yml` includes the role in compose and in swarm, an empty swarm worker included. Only the CLI tests that need a finished deploy run after it. A host that cannot join stops no other host: the others get their agent, and the deploy ends red and names the one. Without a host in the `web-app-wazuh` group no task of the role runs.

The role installs the vendor's signed package at the version of the manager, enrols the host, and ends only when the manager lists the host as active. A host the manager does not admit to its agent port yet, such as one that a deploy with `--limit` adds, is admitted first.

| Deploy | What happens to the agent |
|---|---|
| All applications, or a list with `web-app-wazuh` | It is brought into the wanted state and checked |
| A list without `web-app-wazuh` | It stays as it is and is checked. Only what this deploy knows better is written anew: the profiles of the applications, what `wazuh-watch.service` expects of them, and the check from outside |
| The operator paused Wazuh | It stays as it is, and a warning names the host |
| A host with Arch Linux | None is installed, and a warning names the host |

The check asks the manager. When it does not list the host as active, the deploy fails and names the host.

After you add Wazuh to the inventory, or upgrade to the first release with this role, deploy Wazuh once before you deploy with a list that leaves it out. Until then no host has an agent, so such a deploy fails on every host, and the check from outside raises an alarm every 15 minutes.

The agent sends the lines of the applications, see [Lines of the applications](#lines-of-the-applications). The file and rootkit checks are off, and it reads no log of the host itself yet. [monitoring.md](../../docs/security/monitoring.md) lists how far Wazuh is meant to watch each application.

## Lines of the applications

One journal source in [ossec.conf.j2](./templates/ossec.conf.j2) covers every application of the host, so no role has to register itself. It takes each journal entry with a value in the field `INFINITO_APPLICATION`:

- A container writes the field through its log driver, see [22_logging.yml](../../group_vars/all/22_logging.yml).
- A role whose contract says `log: unit:<name>` gets the field through a file beside the unit of that name. The unit writes it from its next start on. The deploy does not restart it, and its marker does not notice a unit that has not started again yet.

The lines of `web-app-wazuh` stay out, so Wazuh does not read itself. Docker splits a line above 16 KB, and only its first part is read (`CONTAINER_PARTIAL_ORDINAL`).

```mermaid
flowchart LR
    A[container or unit] --> J[journal]
    J --> C[wazuh-logcollector]
    C -->|/run/wazuh-relay| R[wazuh-relay.service<br/>redacts, asks the profile]
    R --> Q[wazuh-agentd]
    Q --> M[manager]
```

[relay.py](./files/python/relay.py) runs as an unprivileged account between the log collector and the sender of the agent. Nothing reaches the sender, its queue or the manager before it passed there:

- **Redaction:** the `LOG_REDACTION_RULES` that Loki uses too, plus the rules under `relay.rules`: token routes, the request in an error line of the front proxy, and every query string.
- **Profile:** `full` sends every line. `events` sends only lines that start like one of `relay.forms`, which are sign-ins and administration. A form belongs to one role, except the shared `signin result=` line. A role without a contract counts as `relay.profile`.
- **Front proxy:** its access lines carry the name of the application the request was for. For an application with the profile `events` a request leaves the host only when the front proxy gave it one of its `request_classes`. A visitor of the onion service has no address. An error line of the front proxy stays a line of the front proxy. An access line whose end is missing stays on the host, because its end names the application. So do the lines of `web-app-wazuh` itself.
- **Name:** the application travels as `infinito.application`, and the manager stores it in `service.name`. A sign-in at Keycloak belongs to the application the visitor was sent back to.
- **Facts:** the relay reads what a rule needs out of the line, so no rule has to know how an application writes: `sign-in` with its outcome, the attack class of a request, and the address of the visitor. The addresses of one IPv6 network of the size /64 count as one visitor.
- **New sign-ins:** the relay knows a sign-in by the form of its line. A new form goes under `relay.forms` with a sample in [_sign_ins.py](./tests/unit/python/files/_sign_ins.py).

The profile stands in the contract of the role. The inventory overrides it for one application, and the next deploy of any application puts it into effect:

```yaml
applications:
  web-app-nextcloud:
    services:
      nextcloud:
        monitoring:
          profile: full
```

The relay holds a line while the agent is offline or its queue is full, and the log collector waits with it. `/run/wazuh-relay/state.json` counts per application how many lines were received, sent and withheld. It holds no text of a line.

## Reports about the containers

[watch.py](./files/python/watch.py) runs on every watched host as `wazuh-watch.service`. It follows the events of the container engine and the report of [sys-ctl-hlth-runtime](../sys-ctl-hlth-runtime/README.md), and writes one journal entry for each of these:

| `event.action` | What happened |
|---|---|
| `container-shell` | Somebody opened a shell that waits for commands with `docker exec`. Health checks, single commands and steps of a running deploy are left out. A deploy counts as running for `watch.pause_seconds` after its last step. Only the first 2048 characters of a command are read. A command that ends in the name of a shell behind a program such as `env`, `sudo` or `timeout` counts as one, so `env which bash` is a false alarm |
| `container-memory` | The kernel ended a process because the container had no memory left |
| `container-exit` | A container ended, unless a job was done. It only counts for the restart loop |
| `container-power` | A new container is privileged, uses the network or the processes of the host, has the capability `SYS_ADMIN` or holds the socket of the container engine or a folder above it, and `watch.powers` does not say so |
| `critical-vulnerability` | The scan found a vulnerability of the highest severity in the image of an application, repaired by its maker or not. It is reported once |

A role whose container needs one of these rights declares it in `watch.powers`. A lint compares the list with the roles.

## Marker

At the end of each deploy the role proves that Wazuh sees the applications. It writes one line with a value of this deploy where each application logs, and looks for it in the events of Wazuh under the name of the application:

| Contract | Where the marker goes |
|---|---|
| A role with a container | The output of the first process of its container |
| `log: unit:<name>` | The journal, with the fields the unit sets |
| `log: proxy` | A request to the application through the front proxy |

With the profile `events` the marker has the form of a sign-in. A deploy with a list of applications marks only those. A paused application is left out. In swarm every node marks the containers it finds, and the host of the manager names an application that runs on no node.

The role looks at all applications before it reports. For each one Wazuh does not see it prints the last station the marker reached and the next command. With `RUNTIME` `dev`, `act` or `github` the deploy fails, otherwise it warns and sends a message through [sys-ctl-alm-compose](../sys-ctl-alm-compose/README.md).

| Last station | Meaning |
|---|---|
| it runs nowhere | No host has a container of the application |
| its log takes no line | The container ends or closes its output, or the unit sets no field |
| the log of the application | The line did not reach the journal |
| the journal | The log collector or the relay does not run |
| the redaction service | The relay withheld the line |
| the Wazuh agent | The line left the relay, so the way to the manager or its content is broken |

[sys-ctl-hlth-wazuh-agent](../sys-ctl-hlth-wazuh-agent/README.md) goes on checking between two deploys.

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
| `marker` | How often a marker is written, and how often it is looked for each time |
| `collector` | Lines the agent holds while the relay is busy, and the pause before it tries again |
| `relay` | The profile of a role without a contract, the additional redaction rules, the forms of the profile `events`, and the `views` that read an address out of an access log |
| `watch` | What the host reports about its containers and their images, and which rights the containers of a role may have |

Set `state` to `absent` and deploy before you take Wazuh out of the inventory. Without Wazuh in the inventory the role no longer runs, so it cannot remove anything.

## Address of the manager

The agent dials the mesh address of the manager when both hosts share a WireGuard mesh, and the inventory name of the manager otherwise. Every host has to resolve that name; an `ansible_host` of the manager does not replace it. The other way round, the host of the manager has to resolve the `ansible_host` or the name of every host, or the deploy ends red and names the host.

In swarm the manager runs on the stack host. In compose a host with its own Wazuh is its own manager, and every other host joins the first host of the `web-app-wazuh` group.

## Further Resources

- [Wazuh agent enrolment](https://github.com/wazuh/wazuh/blob/v5.0.0/docs/ref/modules/client/README.md#enrolling-or-re-pointing-an-agent)
- [Wazuh agent settings](https://github.com/wazuh/wazuh/blob/v5.0.0/docs/ref/modules/client/configuration.md)
