# Log Collector

## Description

Host-level [Grafana Alloy](https://grafana.com/docs/alloy/latest/) collector that reads the journal of a server host and pushes every line to [Loki](../web-svc-loki/README.md).

## Overview

`tasks/stages/02_server.yml` includes the role on every server host, in compose and in swarm, including the NFS and backup hosts; it does nothing while no host of the inventory is in the `web-svc-loki` group. The collector is a node-local compose stack under `/opt/compose/svc-log-collector/`, started with the compose wrapper on each host independently of any swarm stack, so a host outside the swarm ships its journal too.

The journal is the single source because of the logging contract of `sys-svc-container` and `sys-svc-journalctl`: every container logs to journald with its application id as tag and as the `DOCKER_LOG_LABEL` label, and the journal is persistent.

## Features

- **Journal source:** `loki.source.journal` reads `/var/log/journal` (bind-mounted read-only) and keeps its position under `/opt/compose/svc-log-collector/data`, so a restart resumes where it stopped; `services.svc-log-collector.journal_max_age` bounds the first read.
- **Logs of pods:** the pods of Kubernetes do not log to the journal. There `loki.source.file` also reads the files below `/var/log/pods` (bind-mounted read-only), with the label `source="pods"`. The namespace is the role id, so it becomes `application`; the standard output of the reverse proxy is its access log, and the pods of the cluster itself (`kube-*`) are `system`. The access lines of every other app are told from its errors as on the other modes. A deploy into a customer's cluster (`svc-k8s-api`) has no server of that cluster, so no collector reads its pods.
- **Labels:** `application` (the `DOCKER_LOG_LABEL` journal field), `container`, `unit`, `identifier`, `level`, `host` and `log_class`. `log_class` is `access` for the access log of the reverse proxy and for every container line in the form of an access line, `application` for every other container line, `security` for SSH, sudo, logind and polkit units and the auth syslog facilities, and `system` otherwise; Loki's retention is set per class.
- **Access lines of every application:** an access line records one request: who asked, when, for what, and with which result. A container line that has one of the forms in `services.svc-log-collector.access_lines` from its first to its last character gets the class `access`, whichever application wrote it and whether it came from stdout or stderr. The critical-line alerts of Loki and Grafana read the class `application` only, so a visitor who opens `/panic` on such an application does not raise them. The forms are:
  - `combined`: the common and the combined log format of nginx, Apache and Python's `http.server`: address, two fields, time in brackets, request in quotes, status and size.
  - `oauth2_proxy`: the request log of OAuth2 Proxy.
  - `uvicorn`: the access log of Uvicorn.
  - `caddy`: the JSON access log of Caddy (`http.log.access`).
- **When in doubt, `application`:** the whole line has to have the form. A stack trace that quotes a request keeps its class and its alert, and so does an access line with unquoted text of the application behind it, or with a user agent or referrer that starts with an unusual character such as `!`. Request lines in other forms keep the class `application` too, so an alert word in their path still raises the alerts. Examples are the JSON logs of single applications, Rails request lines (they carry the exception of the request as well), PHP-FPM, Werkzeug with a logger prefix, Gin, and Apache's `vhost_combined`.
- **Labels of these lines:** an application gets at most one more Loki stream per host for its access lines. For that, `container` and `level` of these lines are structured metadata instead of labels. Query them as `{application="<id>", log_class="access"} | container="<name>"`.
- **Access log of the reverse proxy:** the reverse proxy writes its access log to stdout and its error log to stderr, and Docker's journald driver stores a container's stdout lines at journal priority 6 and its stderr lines at priority 3. Every line of an application in `LOG_COLLECTOR_ACCESS_LOG_APPLICATIONS` (`svc-prx-openresty`) at priority 6 is classed `access`, whatever its form, and keeps all labels. The proxy's error log stays `application` and still raises the alerts: a request it logs as an error, such as a missing file under the CDN location (`open() "<path>" failed`), carries the request path into an `application` line, and an alert word in that path raises both alerts. The same holds for the error log of a web server inside an application.
- **Self-exclusion:** lines of the collector itself, of `web-svc-loki` and of `web-app-grafana` are dropped before they are sent.
- **Source redaction:** the shared `LOG_REDACTION_RULES` of [22_logging.yml](../../group_vars/all/22_logging.yml) run as `stage.replace` stages before a line leaves the host; the Loki gateway applies them again.
- **Authenticated push:** `loki.write` sends to `https://loki.<DOMAIN_PRIMARY>/loki/api/v1/push` with the `push_token` of `web-svc-loki` as bearer token, read from the `0600` env file, and with the tenant header `X-Scope-OrgID`. Pushes retry with backoff (`services.svc-log-collector.push`) while Loki is not reachable.
- **Token rotation:** a `401` is not retried, so a collector presenting a replaced `push_token` would lose every batch it sends. After a routine rotation the gateway of `web-svc-loki` therefore keeps accepting the replaced token for a bounded grace window until the server stage has redeployed the collector on every host; see its README for the window and the `--leaked` switch.

## Further Resources

- [Alloy `loki.source.journal`](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.source.journal/)
- [Alloy `loki.write`](https://grafana.com/docs/alloy/latest/reference/components/loki/loki.write/)
