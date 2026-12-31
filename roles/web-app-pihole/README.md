# web-app-pihole

Deploys [Pi-hole](https://pi-hole.net/), a DNS sinkhole for ads and trackers, as a Docker-based service within the Infinito.Nexus platform.

## Description

[Pi-hole](https://pi-hole.net/) is a DNS server that returns no address for ad and tracker domains, with a web admin dashboard.

## Overview

This role deploys Pi-hole as a containerized service within the Infinito.Nexus platform. Access is protected by OAuth2/Keycloak SSO, with RBAC enforced via OpenLDAP group membership.

The role publishes neither the DNS port nor the DHCP port, so only containers on Pi-hole's own network can ask it, and it hands out no addresses.

## Features

- **OAuth2/SSO protection** via Keycloak and oauth2-proxy
- **RBAC**: only users in the `web-app-pihole-administrator` group can access the dashboard
- **OpenLDAP integration** for group synchronization
- **Logout button** injected into the Pi-hole admin navbar via JavaScript
- **Auto-redirect** from Pi-hole's 403 page (body class `page-error403`) to `/admin/`, never from `/admin/` itself
- **Redis** session storage for oauth2-proxy
- **Prometheus** metrics support
- **No root under Kubernetes:** The pod runs as `1000:1000`, the user `pihole` of the image. The start of the image sets capabilities on its server and ends without root, so the pod starts with `files/shell/start_pod.sh`: it gives a new configuration its DNS servers, creates the database of the block lists and starts the server itself. In place of the timed jobs of the image it empties the logs once a day and loads the block lists again when they are older than `services.pihole.pod.gravity_days`. A pod cannot be a DHCP server.

## Access

After deployment, Pi-hole is available at:
`https://pihole.<DOMAIN_PRIMARY>/admin/`

The onion sibling hands every request over to that clearnet URL (`reachability.handover` in `meta/networks.yml`): with SSO on, FTL runs without a password, and its DNS-rebinding guard answers 403 to every Host but `webserver.domain`.

Access is protected by SSO. Users must be members of the `web-app-pihole-administrator` group in Keycloak/LDAP.

## Dependencies

- `web-app-keycloak` for SSO/OIDC authentication
- `svc-db-openldap` for LDAP group synchronization

## Variants

| Variant | Description |
|---|---|
| 0 | Default deploy with OAuth2/Keycloak protection |

## E2E Tests

Four Playwright scenarios are tested:

1. Pi-hole is protected: unauthenticated access redirects to Keycloak
2. Admin can log in via SSO and access the dashboard
3. Biber (non-admin) is denied access
4. Admin can log out via the logout button

## Further Resources

- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/5fUNgLQPtGZPUmCWCNBuhv)
