# Content Delivery Network

## Description

[Nginx](https://nginx.org/) is a high-performance web server and reverse proxy.
This role wraps Nginx as an internal Content Delivery Network that serves static assets such as CSS and JavaScript bundles for other web applications in the stack.

## Overview

This role deploys an Nginx-based CDN container behind the project's standard reverse proxy and exposes the canonical `cdn` service so that other roles can consume it through `services.cdn`.
It also publishes the `css` and `javascript` aliases as canonical references back to `cdn` so dependent applications can opt into either alias without duplicating configuration.

## Features

- **Canonical CDN service:** Provides the primary `cdn` service entry consumed via `services.cdn` across the stack.
- **Aliased asset channels:** Exposes `css` and `javascript` as canonical aliases of `cdn` for clearer per-asset wiring.
- **TLS-aware delivery:** Runs behind the project's reverse proxy and inherits its certificate management.
- **No root under Kubernetes:** One pod builds the npm mirror into its own volume and serves it without root; the front proxy hands `/npm/` of the CDN's domain on to it. The mirror is built again only when the build script or a role's `package.json` or `package-lock.json` changed. Versions that are already there stay, because pages of roles that were not deployed again still ask for them. `/npm/` exists under the CDN's own domain only, so there `/_infinito/cdn/npm/` answers 404; no role asks for it.
- **Same-origin path:** Every front-proxy vhost also serves the CDN tree under `/_infinito/cdn/`; `lookup('cdn', ...)` and `lookup('design', ...)` return those host-relative URLs as `relative_urls`, so a page served on any network loads its assets from its own host.
- **Container-managed:** Deploys via Docker Compose with project-standard healthchecks, restart policy, and resource limits.
- **Two flavors:** `services.cdn.flavor: internal` builds the npm mirror with a one-shot stack; any other value serves the files through the front proxy only. A deploy that finds the build stack of a former `internal` flavor takes it down and removes its folder; the files it served stay.
- **Matomo and Prometheus aware:** Toggles tracker and metrics integration based on the presence of the corresponding application roles.

## Further Resources

- [Nginx](https://nginx.org/)
- [Content delivery network on Wikipedia](https://en.wikipedia.org/wiki/Content_delivery_network)
