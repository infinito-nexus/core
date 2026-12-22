# Hostname

This Ansible role ensures that the target host’s system hostname is set to the inventory hostname.

## Description

- Uses the built-in `hostname` module to apply the `inventory_hostname` value  
- Idempotent: only changes the system name if it differs  
- No external dependencies

## Overview

1. **Task**  
   - `set hostname to {{ inventory_hostname }}`  
     Applies the desired hostname.
2. **Module**  
   - Leverages Ansible’s [`hostname`](https://docs.ansible.com/ansible/latest/collections/ansible/builtin/hostname_module.html) module.

## Features

- Simple and lightweight
- Automatically adapts to your inventory names
- Safe to run repeatedly
- Optional local `/etc/hosts` entries for deploys whose domains exist in no DNS

## Local Hosts Entries

A deploy whose `DOMAIN_PRIMARY` exists in no DNS (a LAN-only host) cannot resolve its own vhosts, so the probes the deploy runs on the target fail with `Name or service not known`.
The role then writes one managed block into `/etc/hosts`, configured per host in the inventory:

```yaml
applications:
  sys-hostname:
    services:
      hosts:
        self_resolve: true
        entries:
          - ip: 192.168.178.20
            names: [nas.lan, printer.lan]
```

| Key | Default | Effect |
|---|---|---|
| `self_resolve` | `false` | Maps every domain the deploy serves on the host to `127.0.0.1`. |
| `entries` | `[]` | Adds one line per entry: a valid IPv4 or IPv6 address (quote IPv6) and a non-empty list of names. |

- The block is written in the constructor stage, before the pre-flight checks and the deferred vhost probe resolve any deploy domain, so `getent hosts` finds the names there.
- The block sits at the top of `/etc/hosts`; the resolver takes the first matching line, so the block wins over every line below it, including the `127.0.1.1` hostname line.
- A name listed in `entries` keeps its manual address; `self_resolve` adds no second line for it.
- With `self_resolve: false` and no `entries` the block is removed again.
- `infinito administration inventory validate` and the deploy reject an entry without a valid IP or without names.
- Hosts inside a container skip the block, as they skip the hostname line: the container runtime owns their `/etc/hosts`.
- Only the target host resolves through the block. Containers (`extra_hosts`) and other LAN devices need their own DNS.
