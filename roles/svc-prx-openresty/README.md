# OpenResty

This role deploys an OpenResty container via Docker Compose, validates its configuration, and restarts it on changes.

## Description

- Runs an OpenResty container in host network mode  
- Mounts NGINX configuration and Let’s Encrypt directories  
- Validates the OpenResty (NGINX) configuration before any restart  
- Restarts the container only if the configuration is valid  

## Overview

1. Loads the base Docker Compose setup  
2. Adds the OpenResty service  
3. Defines handlers to validate and restart the container  
4. Triggers a restart on configuration changes  

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.
- **Check page against crawlers:** While an application on the host switches `crawlers.check.enabled` on, the service `anubis` runs beside the proxy and answers it over a socket file. It has no port and no root rights, and its file system is read-only. In Compose it has no network either; Swarm cannot switch the network of a service off. See [sys-front-crawlers](../sys-front-crawlers/README.md) for the rules, the free ways and what it stores about visitors.
- **Readable access line:** Every request names its application, a class when it looks like an attack, and a mark when it asks for an onion address.

## Check page

[Anubis](https://github.com/TecharoHQ/anubis) by Techaro stands under the MIT licence (Copyright 2025 Xe Iaso).

The role builds `anubis_custom` from the published image: [files/anubis/Dockerfile](files/anubis/Dockerfile) puts the program of that image on the base image of the proxy, because the published one has no shell to remove a socket file a stopped container left behind. [files/anubis/policy.yml](files/anubis/policy.yml) names the search engines that pass because their published addresses prove them, and gives everybody else the same check. It refuses nobody by name and asks no outside service. An engine that proves itself only over DNS, like Yandex, stays out: a slow DNS answer would let everybody pass who calls themselves by its name.

The authors ask that their name and picture stay on the page, so the proxy leaves both there. It adds a text for every picture, reads the state of the check out to screen readers and shows the way to sign in.

## Developer notes

### Access line

OpenResty writes one line per request to the standard output of its container.
Only servers and locations with `access_log off`, such as the health checks, write none.
The redirect from plain HTTP to HTTPS is one of them, and the HTTPS request that follows it writes its own line.
The line is the combined log format with three more quoted fields at its end:

```text
ADDRESS - - [TIME] "METHOD PATH PROTOCOL" STATUS BYTES "REFERER" "USER_AGENT" "APPLICATION" "CLASS" "ONION"
```

| Field | Value |
|---|---|
| `PATH` | The decoded path without its query, as the virtual host rewrote it. What follows a token route such as `/password/reset/` is `[redacted]`. |
| `PROTOCOL` | `HTTP/` and a version of two digits, or `-` when the client wrote it in another way. |
| `REFERER` | The decoded Referer without query, fragment and credentials, redacted like the path, or `-`. |
| `APPLICATION` | The application id of the virtual host, or `-` for a host without an application. |
| `CLASS` | `sqli`, `xss`, `traversal` or `probe` for a suspicious request, else `-`. |
| `ONION` | `onion` when the request names an onion address as its host, else `-`. All onion visitors share one `ADDRESS`, which belongs to the node. |

The order of the fields is fixed, and a new field goes to the end.
OpenResty writes a double quote inside a value as `\x22`, so a client cannot end a field early or add one.
`log_field_max_length` in [services.yml](./meta/services.yml) limits the method, the path, the Referer and the user agent, which keeps the line below the 16 KiB at which Docker cuts it.
The line holds no query, no cookie and no Authorization header.
With `DEBUG` enabled the line has another layout and may be longer, but it ends with the same three fields.
The address, the user agent and the Referer can be personal data, so an operator should name them in the privacy notice.

One line per case:

| Case | Line |
|---|---|
| HTTPS | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET /about HTTP/1.1" 200 5120 "https://blog.example.org/start" "Mozilla/5.0" "web-app-wordpress" "-" "-"` |
| Websocket | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET /live HTTP/1.1" 101 420 "-" "Mozilla/5.0" "web-app-wordpress" "-" "-"` |
| Default server | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET / HTTP/1.1" 404 62 "-" "Mozilla/5.0" "-" "-" "-"` |
| Onion | `172.17.0.1 - - [24/Dec/2026:05:38:52 +0000] "GET /about HTTP/1.1" 200 5120 "-" "Mozilla/5.0" "web-app-wordpress" "-" "onion"` |
| `sqli` | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET /item HTTP/1.1" 200 5120 "-" "Mozilla/5.0" "web-app-wordpress" "sqli" "-"` |
| `xss` | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET /search HTTP/1.1" 200 5120 "-" "Mozilla/5.0" "web-app-wordpress" "xss" "-"` |
| `traversal` | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET /download HTTP/1.1" 200 5120 "-" "Mozilla/5.0" "web-app-wordpress" "traversal" "-"` |
| `probe` | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET /.env HTTP/1.1" 404 299 "-" "Mozilla/5.0" "web-app-wordpress" "probe" "-"` |
| Path above the root | `203.0.113.7 - - [24/Dec/2026:05:38:52 +0000] "GET  HTTP/1.1" 400 154 "-" "-" "web-app-wordpress" "traversal" "-"` |

### Application

The `vhost_applications` lookup lists every domain of every role, the onion names and the redirect sources included.
A name that a role declares carries that role, even when it only redirects.
Any other redirect carries the application it leads to, or `web-opt-rdr-domains` when it leads to another host.

### Class of a suspicious request

OpenResty decodes the path and the query twice and compares them with the patterns under `request_classes` in [services.yml](./meta/services.yml).
The first matching pattern decides, and only its class is logged.
The class describes the request.
It blocks nothing, and it does not say that the attack worked.
A `-` is no proof of a harmless request, because the patterns know common attacks only.

These harmless requests also get a class:

- A search for `<script>` or for another tag of that kind gets `xss`.
- A search for `/etc/passwd` gets `traversal`, and so does a file browser that opens `../`.
- A search that quotes a condition such as `' or 1=1` gets `sqli`.

These cases stay without a class or without an application:

- Request bodies and headers are not read, so an attack inside a form or a cookie has no class.
- OpenResty refuses a broken path, such as one above the root, with status 400 before it reads the headers. Its line has an empty `PATH` and no onion mark. On plain HTTP it also has no application, and over HTTP/2 it has no class.
- OpenResty logs bytes that are no HTTP request as `"-  -"`. Their class is read from the bytes as sent, and the line names the application only when they came over TLS.

## Further Reading

- [OpenResty Docker Hub](https://hub.docker.com/r/openresty/openresty)  
- [OpenResty Official Documentation](https://openresty.org/)  
- [Ansible Docker Compose Role on Galaxy](https://galaxy.ansible.com/)  
