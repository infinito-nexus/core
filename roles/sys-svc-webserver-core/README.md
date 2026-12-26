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
- **Redacted request path**: both access log formats write the path without query string, Referer or basic-auth user. Path segments after a password-reset, e-mail confirmation, e-mail login or account activation route (e.g. `/password/reset/`, `/confirm-email/`) are written as `[redacted]`; extend the `$infinito_access_log_path` map in [nginx.conf.j2](./templates/nginx.conf.j2) for further token routes.
