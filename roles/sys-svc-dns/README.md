# sys-svc-dns

## Description

Bootstrap and maintain **DNS prerequisites** for your web stack on Cloudflare.

This role validates credentials and (by default) ensures:

- **A (and optional AAAA) records** on the **apex** (`@`) for all **base SLD domains**
- **Wildcard A/AAAA records** (`*.parent`) for parent hosts via `sys-dns-wildcards`
- *(Optional)* **CAA** records for Let’s Encrypt (kept as a commented block you can re-enable)

Runs **once per play** and is safe to include in stacks that roll out many domains.

---

## Overview

This role cloudflare DNS bootstrap: parent host A/AAAA (and optional CAA), runs once per play.

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.

## What it does

1. **Probe every domain over IPv6** in the `standard` flavor, with or without a DNS provider:
   - Requests `http://[networks.internet.ip6]:80/` once per domain of `SYS_SVC_DNS_PROBE_DOMAINS`, with the domain as `Host` header. Any HTTP status counts as an answer.
   - Reports every domain that got no answer and stores them in `NETWORK_IPV6_PROBE_UNANSWERED`.
   - The probe runs on the host itself, so it proves that the edge serves the address. It cannot see a provider or upstream firewall that drops inbound IPv6.
2. **Validate the Cloudflare API token** (`API.cloudflare.api_token`) is present (early fail if missing).
3. **Ensure apex A/AAAA exist** for every **base SLD** in `SYS_SVC_DNS_BASE_DOMAINS`:
   - Writes `@  A` → `networks.internet.ip4`
   - Writes `@ AAAA` → `networks.internet.ip6` while `NETWORK_AAAA_PUBLISHED` holds, and removes every apex AAAA otherwise
4. *(Optional)* **CAA records** for all base SLDs (commented in the tasks; enable if you want CAA managed here).
5. **Ensure wildcard parent DNS exists** (`*.parent` derived from children):
   - Delegates to [`sys-dns-wildcards`](../sys-dns-wildcards/README.md)
   - Creates `A` wildcard records on the Cloudflare zone, plus `AAAA` under the same gate, optionally proxied.

## AAAA gate

`NETWORK_AAAA_PUBLISHED` requires a global `networks.internet.ip6`. In `legacy` that is enough, as on `main`. In `standard` the IPv6 probe of this deploy must also have reached every domain: one unanswered domain withholds every AAAA record, because all domains share one address and its apex and wildcard records.

> Parent hosts example:  
> `c.wiki.example.com` → **parent** `wiki.example.com` (plus `example.com` apex)
