# Webserver

## Description

This Ansible role installs and configures **NGINX** as a core HTTP/stream server on Arch Linux systems. It provides:

- **HTTP serving** with MIME types, gzip compression, caching, and custom `NGINX.conf` templating.
- **TCP/UDP stream support** via the NGINX Streams module.
- **Directory management** for configuration, `sites-available`/`enabled`, cache, and data.
- **Debugging helpers**: log formats and instructions for general and detailed troubleshooting.

## Overview

This role installs and configures Nginx HTTP and stream modules with performance-tuned defaults.

## Features

- **Package installation** of `NGINX` and `NGINX-mod-stream`.
- **Idempotent setup**: tasks run only once per host.
- **Configurable reset and cleanup** modes to purge and recreate directories.
- **Custom `NGINX.conf`** template with sensible defaults for performance and security.
- **Stream proxy support**: includes `stream` block for TCP/UDP proxies.
- **Cache directory management**: cleanup and recreation based on `CLEANUP`.
- **Address of the visitor under Kubernetes**: the server drops an `X-Forwarded-For` that a caller sends along, so that no pod passes for a visitor.

## Debugging Tips

- **General logs**: `journalctl -f -u NGINX`
- **Filter by host**: `journalctl -u NGINX -f | grep "{{ inventory_hostname }}"`
- **Enable detailed format**: set `applications.sys-svc-webserver-core.services.svc-webserver-core.debug.enabled: true` (it falls back to `DEBUG` via `lookup('debug')`) and reload NGINX.
- **Redacted access line**: both access log formats write no query string and no basic-auth user, and they write what follows a token route such as `/password/reset/` as `[redacted]`. Extend `token_routes` in the [services.yml of svc-prx-openresty](../svc-prx-openresty/meta/services.yml) for further token routes. The [README of svc-prx-openresty](../svc-prx-openresty/README.md) describes every field of the line.
