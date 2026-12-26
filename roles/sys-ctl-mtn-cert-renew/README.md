# NGINX Certbot Automation

## Description

This role automates the setup of an automatic [Let's Encrypt](https://letsencrypt.org/) certificate renewal system for NGINX using [Certbot](https://certbot.eff.org/). It ensures that SSL/TLS certificates are renewed seamlessly in the background and that NGINX reloads automatically after successful renewals.

## Overview

Optimized for Archlinux systems, this role installs the `certbot-NGINX` package, configures a dedicated `systemd` service for certificate renewal, and integrates with a `sys-timer` to schedule periodic renewals. After a renewal, NGINX is reloaded to apply the updated certificates immediately.

### Kubernetes

In a cluster the proxy runs as pods, so there is no container to restart. After certbot, the unit runs `files/python/script.py` instead. It reads `LETSENCRYPT_LIVE_PATH`, names the Secrets with the functions the deploy uses, and compares them with the ones the proxy mounts.

| What happens | What the program does | Exit code |
|---|---|---|
| A new certificate | It brings the new Secrets into the cluster, waits while the pods roll one server after the other, and deletes the Secrets it replaced. The next deploy finds nothing to change. | 0 |
| The same certificate | It only reads. | 0 |
| A server does not answer | The other servers get the certificate. A warning in the journal names the lost server. The cluster starts a new pod there when the server is back. | 0 |
| A server answers, but its new pod does not start | It tells the cluster to return to the old certificate, and the message names the server and the reason. It does not wait for the pods to return. | 1 |
| The run before was killed | It finishes that rollout. When the pods do not start, it returns to the certificate that a ready pod still serves, or else to the one the killed run took away. | 0 or 1 |
| The cluster refuses a call | It asks again for one minute, and until the time is over while the pods roll. The next run goes on from there. | 1 when the refusal lasts |
| A certificate is gone from the folder | It changes nothing, because only a deploy takes files away. Each run fails until that deploy. | 1 |

With exit code 1 the unit fails, and `SYS_SERVICE_ON_FAILURE_COMPOSE` raises the alarm.

The rollout is over when the DaemonSet says so. It does not count a server that is silent, so the others do not wait for it. The warning takes the names from the pods that are left there, so the program needs no right to read the servers.

One case is different: the container runtime of a server dies while its new pod starts, and the server still reports this itself. Its old pod then counts as ready, and the others wait. When the time is over, the old certificate returns with exit code 1. The next run passes over that server.

The program keeps a small file on `STACK_HOST`, `<DIR_VAR_LIB_NODE>/sys-ctl-mtn-cert-renew/state.json`. It holds no key. It holds the names of the servers, because a server that is shut down in order may leave no pod that names it. During a rollout it also holds the volume from before, so the next run can return to it. A deploy deletes the file, so it also ends the warning about a server that is gone for good.

While a server is lost, the old Secrets stay, because its old pod may start again. They also stay when a run ended before it could delete them. The next deploy removes them.

The program also runs when certbot failed for one domain, so the renewed certificates of the others still arrive.

The timer runs on `STACK_HOST` alone, where certbot keeps the certificates. While that server is down, nothing is renewed and nothing raises an alarm.

In the own cluster it acts as the account `infinito:cert-renew`, which reaches only the DaemonSet, the pods and the Secrets of the proxy. In a customer's cluster it acts as the deploy account. The settings are listed in [svc-prx-openresty](../svc-prx-openresty/README.md#renewed-certificates-under-kubernetes).

### Key Features

- **Automatic Renewal:** Schedules unattended certificate renewals using sys-timers.
- **Seamless NGINX Reload:** Reloads the NGINX service automatically after successful renewals.
- **Systemd Integration:** Manages renewal operations reliably with `systemd` and `sys-ctl-alm-compose`.
- **Quiet and Safe Operation:** Uses `--quiet` and `--agree-tos` flags to ensure non-interactive renewals.

## Purpose

The NGINX Certbot Automation role ensures that Let's Encrypt SSL/TLS certificates stay valid without manual intervention. It enhances the security and reliability of web services by automating certificate lifecycle management.

## Features

- **Certbot-NGINX Package Installation:** Installs required certbot plugins for NGINX.
- **Custom Systemd Service:** Configures a lightweight, dedicated renewal service.
- **Timer Setup:** Uses sys-timer to run certbot renewals periodically.
- **Failure Notification:** Integrated with `sys-ctl-alm-compose` for alerting on failures.

## Learn More

- [Certbot Official Website](https://certbot.eff.org/)
- [Let's Encrypt](https://letsencrypt.org/)
- [Systemd (Wikipedia)](https://en.wikipedia.org/wiki/Systemd)
- [HTTPS (Wikipedia)](https://en.wikipedia.org/wiki/HTTPS)
