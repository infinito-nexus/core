# NGINX Docker Reverse Proxy

## Description

This Ansible role deploys **NGINX** as a high-performance [reverse proxy](https://en.wikipedia.org/wiki/Reverse_proxy) in front of Docker-hosted services.  
It provides automatic TLS integration, WebSocket support, and a flexible templating system for per-application configuration.

## Overview

Optimised for Arch Linux, the role installs NGINX, prepares opinionated configuration snippets and exposes a simple interface for other roles to drop in new virtual-hosts.  
It plays well with **Let’s Encrypt**, **OAuth2 Proxy**, and your existing Docker stack.

## Purpose

The goal of this role is to deliver a **hassle-free, production-ready reverse proxy** for self-hosted containers, suitable for homelabs and small-scale production workloads.

## Features

- **Automatic TLS & HSTS**: integrates with the *sys-svc-webserver-https* role for certificate management.  
- **Flexible vHost templates**: *basic* and *ws_generic* flavours cover standard HTTP and WebSocket applications.  
- **Security headers**: CSP from each role's `meta/csp.yml`, plus the per-role headers described in [Security Headers](#security-headers). A role whose CSP sources are derived from other roles renders them in `templates/csp/extras.yml.j2`, a mapping of directive to source list built from lookups only, because the vhost renders outside the role's own vars.  
- **WebSocket & HTTP/2 aware**: upgrades, keep-alive tuning, and gzip already configured.  
- **OAuth2 gating**: drop-in support when *web-app-keycloak's SSO-proxy sidecar* is present.  
- **Modular includes**: headers, locations, and global snippets are factored for easy extension.

## Security Headers

`WEBSERVER_SECURITY_HEADERS` in [04_webserver.yml](../../group_vars/all/04_webserver.yml) holds the platform values. A role overrides any key under `security_headers` in its `meta/server.yml`; an inventory overrides it at `applications.<role>.server.security_headers`.

```yaml
# roles/<role>/meta/server.yml
security_headers:
  nosniff: true
  referrer_policy: strict-origin-when-cross-origin
  permissions_policy: 'camera=(self "https://meet.example.org"), microphone=(self)'
  hsts:
    include_subdomains: true
    preload: true
```

| Key | Header | Where it is rendered |
|---|---|---|
| `nosniff` | `X-Content-Type-Options: nosniff` | every response of a location that includes [content_security_policy.conf.j2](templates/headers/content_security_policy.conf.j2) |
| `referrer_policy` | `Referrer-Policy` | the same locations, only when the upstream sends none |
| `permissions_policy` | `Permissions-Policy` | HTML documents of the same locations |
| `hsts.*` | `Strict-Transport-Security` | the server block of every TLS vhost, via [nginx_ssl_header.j2](../sys-front-tls/templates/nginx_ssl_header.j2); an onion vhost has no TLS and gets none |

The `security_headers` filter rejects unknown keys, wrong types, unknown `Referrer-Policy` tokens, and `preload` without `include_subdomains` or below a one-year `max_age`.

## Access Classes

The edge decides by client address which vhosts and routes answer.

### Sources

A source is a named set of CIDRs. The built-in sources are derived at every render by [sources.py](../../utils/access/sources.py) and exposed as `lookup('access_sources')`:

| Source | CIDRs |
|---|---|
| `any` | every address, the onion listener included |
| `mesh` | `lookup('mesh_ranges')` |
| `lan` | the three `NETWORK_PRIVATE_CIDRS` blocks |
| `docker` | allocated subnets only: the role subnets of the host, the `docker0` slice and, in swarm, the live `docker_gwbridge` and overlay subnets |
| `tor` | no address: every request on the onion listener |

`ACCESS_SOURCES` in the inventory adds operator sources, a name mapped to one CIDR or a list. A name matches `^[a-z][a-z0-9-]*$` and may be neither a built-in name nor a YAML 1.1 bool word (`yes`, `no`, `on`, `off`, `true`, `false`), which Ansible reads as a boolean; `y` and `n` are valid names.

### Classes

`ACCESS_CLASSES` maps a class to source names. [09_access.yml](../../group_vars/all/09_access.yml) ships `public: [any]`, `internal: [mesh, docker]` and `administrator: [any]`, so nothing is locked by default. An inventory value replaces the mapping as a whole and may add classes; the deploy fails when `public`, `internal` or `administrator` is missing or a member names no known source.

### Routes

A role declares routes in `meta/routes.yml`, which lands at `applications.<role>.routes`:

```yaml
paths:
  gateway:
    location: "/"
    class: internal
  ui:
    location: "^~ /ui"
    class: public
ports:
  litellm:
    http: internal
```

`paths.<name>` holds `location`, `class` and optionally `enabled` and `vhost` (a `server.vhosts` key; absent means every vhost). `ports.<service>.<port key>` classes a published port, which only the swarm guard of `svc-swarm-node` enforces. Every path no route covers is `public`. A route at `/` guards the vhost's root location instead, so the role becomes an allowlist; such a role may not ship its own `proxy.conf.j2`. Any other route renders a location only where its class differs from the root's, and redirect and network-handover vhosts render no route. The inventory may override only the class, at `applications.<role>.routes.paths.<name>.class` or `applications.<role>.routes.ports.<service>.<port key>`; `infinito inventory validate` reports a raw CIDR, a `location` or an undeclared route under `routes`. `infinito access` ([`cli/access`](../../cli/access/__main__.py), see its `--help`) writes these keys into the host_vars of every `svc-prx-openresty` host.

### Classification

[access.conf.j2](../sys-svc-webserver-core/templates/access.conf.j2) renders, per class, a `geo $edge_source_<class>` (default `1` for a class holding `any`, else `0`, plus `1` for every CIDR of its sources) and a `map` into `$access_<class>` that also decides the onion listener, into the `maps` directory. `svc-stack` renders it in the front batch and again before each late front, which precedes its own backend, so an overlay is classified by the next render after its backend created it: a later late front of the same run, else the next run.

The slot [access/vhost.conf.j2](templates/access/vhost.conf.j2) is part of every vhost, including role-owned `proxy.conf.j2` overrides and the Matrix synapse servers. While `public` lacks `any` it guards the server scope; every enabled route renders its own location through [html.conf.j2](templates/location/html.conf.j2) with `access_class` and the vhost's SSO gate. A guarded location starts with `if ($access_<class> = 0) { return 418; }`, which runs before `auth_request`, so a refused address never reaches oauth2-proxy or Keycloak. Where a route renders, a path carrying `;` or `%3B` gets `400`, because upstreams such as Keycloak drop path parameters that nginx matches on. The lint `test_vhost_cross_cutting_includes.py` fails every top-level `server` block of an override without the slot.

### Two refusal pages

- `418` turns into `403` with the IP-refusal page `/.infinito/access-refused.html`, rendered per language from the `core` catalogs without any access-request link.
- The RBAC `403` of an SSO-gated location keeps its redirect to the access-request page.

While `public` lacks `any`, the deferred vhost probe and `svc-ctl-hlth-webserver` also accept `403`.

### Onion listener

With `userland-proxy` off, Docker masquerades host-local clients of host-mode ports, and in compose the Tor backend host is the `docker0` address, so no source address tells Tor apart from a container. Tor's web `HiddenServicePort` therefore dials the dedicated listener `ACCESS_ONION_LISTEN` (port `ACCESS_ONION_PORT`), on which only onion vhosts and the default server listen. In compose it binds `127.0.0.1`, which no container or LAN host reaches; in swarm the port is published in host mode, joins the onion backend drop of `svc-swarm-node`, and a request counts only when it arrives on the edge's `docker_gwbridge` address (`ACCESS_ONION_ARRIVALS`), so an overlay peer dialing the edge directly does not. Such a request counts as `tor`, so a class naming neither `tor` nor `any` refuses every onion visitor.

### Narrowing `public`

A `public` without `docker` also refuses the clients that reach a vhost from a container network: Keycloak's backchannel logout calls to the apps, the Prometheus scrape and the compose Playwright runner. Add `docker` to `public` or keep `any` where those must keep working.
