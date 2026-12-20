# Wazuh

## Description

[Wazuh](https://wazuh.com/) is an open-source SIEM and XDR platform providing security monitoring, log analysis, intrusion and vulnerability detection, and compliance support.

## Overview

This role deploys the single-node Wazuh stack (`wazuh.manager`, `wazuh.indexer`, `wazuh.dashboard`) with Docker Compose or Docker Swarm.
A one-shot `wazuh-certs-generator` job creates the internal TLS material before the manager and the indexer start.
It renews the certificates when `certs.yml` or the tool version changed, a file is missing, or a certificate expires within `services.certs_generator.min_valid_days` (30). In swarm the role makes the same expiry check on the host before the stack deploys ([tasks/certs/swarm.yml](tasks/certs/swarm.yml)), and refuses to rotate the CA under a running stack.
The indexer is the stack's own datastore and holds the OpenSearch security configuration, so the role needs no shared database.
The manager's agent event port is published on `DOCKER_BIND_HOST` only. The enrollment service (`1515`) is on, because the manager API registers agents through it, but it requires the vault password `authd_password` and is reachable only inside the stack; agents are pre-registered through the manager API.
Each deploy registers the host's agent (id `001`) with its vault key `agent_key` and replaces the registration when the name or key differs, so rotating `agent_key` and redeploying revokes the old key.
The manager writes raw events to `archives.json` (`logall_json`) in development and CI only; archive indexing into `wazuh-archives-*` stays at the Wazuh default (off) everywhere.
The manager's vulnerability detection data is deliberately not backed up: the feed (`/var/ossec/queue/vd`, volume `wazuh_manager_vd`) and its updater's downloads and offset (`/var/ossec/queue/vd_updater`, volume `wazuh_manager_vd_updater`).
They stay out of backups together, since a restored offset without its feed would stop the download.
The manager downloads the feed again after a restore, which can take a long time.
This matters once agents are enrolled.

## Log collection

Every container logs to journald under one contract, set by requirement 060 in [logging.yml.j2](../sys-svc-container/templates/logging.yml.j2): its role's `application_id` is the journald tag and the value of the container label `DOCKER_LOG_LABEL`. On the manager's host the agent collects every deployed role that renders a compose file, so every app's container logs reach Wazuh by default; Wazuh's own containers are never collected.

- **Opt out** with `services.wazuh.enabled: false` and a `services.wazuh.reason` in the role's `meta/services.yml`. The lint [test_wazuh.py](../../tests/lint/ansible/services/test_wazuh.py) fails an opt-out without a reason.
- **File-only apps** declare their log files on the volume that holds them: `log_files` in `meta/volumes.yml`, glob patterns relative to the volume. The agent reads each from the volume's directory under Docker's root dir, labelled `infinito.app=<application_id>`, and sends every line as `<timestamp> <host> <application_id>: <line>` (`out_format`), so it decodes under the app's own parent decoder and the per-app canary can cover a file as well, while the app's stdout keeps reaching Wazuh through journald, so a declared file only holds events the app does not also print. The lint [test_wazuh.py](../../tests/lint/ansible/services/test_wazuh.py) keeps every pattern inside its volume.
- **Cap** collection with `services.svc-wazuh-agent.collection.all_apps: false` in [sys-svc-wazuh-agent](../sys-svc-wazuh-agent/meta/services.yml); the agent then collects only the roles that ship rules. The default is on.
- **Rules stay opt-in.** A role ships decoders, rules and samples only with a `services.wazuh.rule_block` (see Custom ruleset). Every role opts in the same way; the lint [test_wazuh.py](../../tests/lint/ansible/services/test_wazuh.py) fails an entry that sets more than the keys shown under Rule IDs, a `canary: false` on a role without `services.<entity>.ports.local.http`, and secret probes outside a role with a rule block. Every other collected role gets its base parent decoder `infinito-<entity>`, so its lines are decoded and attributed, and alert only through Wazuh's default rules.

Risks of collecting everything:

- **Rate-limit budget.** Collection reads what journald already stores; it adds no journald load. All containers share `docker.service`'s journald budget (`docker_rate_limit` in [sys-svc-journalctl](../sys-svc-journalctl/meta/services.yml), 30 s and 1000000 lines by default), and a suppression raises rule `100140`. The agent forwards at most `services.svc-wazuh-agent.buffer.events_per_second` (1000) with a queue of `queue_size` (100000); a host whose container log volume stays above that rate loses events at the agent, so measure a busy host's volume (`journalctl --since -1h _COMM=dockerd | wc -l`) before relying on complete delivery.
- **Indexer volume.** Outside dev and CI the manager archives nothing (`logall_json` off), so only alerts reach `wazuh-alerts-*`. Wazuh's default rules match generic words such as "error" or "failed", so a chatty app can add many alerts; tune it with a rule in its own block or opt it out.
- **Personal data.** An alert carries the whole log line in `full_log`. Apps that log IP addresses, e-mail addresses, user names or tokens put them into the alert index, and in dev and CI every collected line also lands in `archives.json`. An app whose logs carry such data either redacts them at the source, as Pixelfed's access log filter does, or opts out with that reason.

## Host agent verification

This role includes [sys-svc-wazuh-agent](../sys-svc-wazuh-agent/README.md) for its own host after it has pre-registered the agents. An opted-in role deployed earlier in the run may already have installed the agent, which then keeps reconnecting until the manager exists.
At the end of its deploy this role waits until every pre-registered agent is `Active` (`agent_control`), for up to three of the agent's reconnect intervals, and then sends a canary line with the self-test tag through journald (`logger`).
The deploy fails unless the canary arrives as rule `100110` in `wazuh-alerts-*`: journald, agent, manager, indexer, end to end.
Each deploy therefore leaves one canary alert (level 3) in the index.

### Per-app canary

After all roles have deployed, the final deploy stage checks the own log path of every app the canary covers and that was deployed in this run (`lookup('deployment').running`), in every runtime including production ([06_app_canary.yml](tasks/06_app_canary.yml), run by this role's destructor hook [tasks/hooks/destructor.yml](tasks/hooks/destructor.yml)). The destructor hooks and the CLI tests run in a block whose `always` unlocks the timers, so a failed check still fails the deploy but never leaves the timers stopped. It sends one HTTP request to the app's published local port on its host, with the app's domain as `Host` header, so a host that cannot reach its own public domain still passes: `GET /INFINITO_WAZUH_CANARY-<entity>-deploy-<timestamp>`. The path needs no URL encoding, so it reads the same in every access log format, a plain line or a JSON record such as a Caddy access log. The app's access log writes it to the container's stdout, journald tags it with the app's tag, and the agent forwards it. The deploy fails unless rule `100111` (`/INFINITO_WAZUH_CANARY-` anywhere in the line, under any `infinito` parent) arrives in `wazuh-alerts-*` with the app's parent decoder and this run's marker. Self-test rule `100110` stays anchored at the start of the line. In swarm mode every node runs an agent, so the canary and the CLI test's check I cover an app wherever its task runs; in swarm it resolves the Wazuh containers through `resolve-container-id`.

Anyone who can reach the app can send such a request and raise a level 3 canary alert. That is harmless: the deploy accepts only its own run's unique marker, so a forged request cannot make a broken log path look healthy.

The canary needs an app whose main service (`services.<entity>`) publishes `ports.local.http` and logs every request to stdout. The canary covers every opted-in app that publishes that port; an app whose port logs no requests sets `canary: false` next to its `rule_block`. Each app with a published local HTTP port is listed under Canary coverage. An app behind the SSO proxy or without HTTP needs another method, which comes with its onboarding. The Playwright spec [test-app-canary.js](files/playwright/test-app-canary.js) runs one dashboard test per canary app, from `CANARY_APPS` in [playwright.env.j2](templates/playwright.env.j2); without one, a single test reports that no app declares a canary.

### Dev and CI checks

In dev and CI only (`RUNTIME` `dev`, `act` or `github`), `test-e2e-cli` runs [files/test/test.sh](files/test/test.sh) after the per-app canary. It starts throwaway `journald` containers labelled for this run and removes them on exit, also on failure, and reads the manager's alerts and archives from its log volume and the indexer API, without `docker exec`. Before it looks for something that must be absent, it waits for a barrier canary through the same path, so absence means not forwarded rather than not yet arrived.

| Criterion | Check |
|---|---|
| B | The self-test tag and the tag of an app that opts in with rules print the same canary text; two alerts arrive, one per parent decoder |
| J | That app's tag and a role's tag the agent does not collect (an inventory role outside the deployment, asserted not collected) each print a line, are recreated and print again; only the collected tag arrives, twice. No archived journald event carries a Wazuh container's ID as its tag |
| I | The app's own secret probes ([files/wazuh/secret_probes.yml](../web-app-pixelfed/files/wazuh/secret_probes.yml) for Pixelfed, sent by [secret_probes.py](files/test/secret_probes.py)) carry one synthetic credential each; none of them may appear in `archives.json`, `alerts.json` or any `wazuh-*` index |

Without an app that opts in with rules, B, I and the app half of J skip, and I also skips for an app without secret probes, while the barrier canary, J's exclusions and the deployed code proof still run, in compose and in swarm. In swarm every Wazuh container is resolved through the stack's running task, and one that does not resolve fails the test.

Known limits of I: it covers the credential types the app's probes declare, not every possible secret. Rule `101003` keeps Laravel's SQL errors including their bound values, by decision, so a value in a failing query reaches Wazuh; the test causes no database error. The front proxy's own access log still holds query strings and token routes (issue #1192); Wazuh does not collect it.

### Canary coverage

Every role whose main service publishes `ports.local.http`, with where its logs reach Wazuh and whether the per-app canary covers it. Every container's output reaches Wazuh through journald (stdout); a role whose access log is a file adds that file. The evidence is the role's own templates first, then the image or the upstream source at the pinned version; [canary-evidence.md](docs/canary-evidence.md) holds the commands and their output. The deploy's per-app canary proves each role marked yes.

| Role | Collected | Canary | Evidence or reason |
|---|---|---|---|
| svc-ai-libretranslate-engine | stdout | yes | Image: gunicorn serves after the `LT_POWERCYCLE` run exits; `GUNICORN_CMD_ARGS` path-only |
| svc-ai-litellm | stdout | yes | The stock proxy runs uvicorn, whose access log is on by default |
| svc-ai-s1 | stdout | yes | Source: `laya-serve` of `laya` `0.6.0` (pinned) runs `uvicorn.run` without `access_log=False` at `info` (`serve.py`) |
| svc-cache-package | stdout, file `/nexus-data/log/request.log` (`package_cache_data`) | yes | Image: `jetty-requestlog.xml` format `"%r"`; logback rolls daily, keeps 90 |
| web-app-akaunting | stdout | yes | Image: `/var/log/apache2/access.log -> /dev/stdout`, `000-default.conf:21` `CustomLog ${APACHE_LOG_DIR}/access.log combined` |
| web-app-baserow | stdout | no | Image: the Caddyfile has no `log`, and the Nuxt server has no request logger |
| web-app-bookwyrm | stdout | yes | gunicorn has no access log (`gunicorn.conf.py` of `bookwyrm-social/bookwyrm` `v0.10.2` sets no `accesslog`), but `bookwyrm/settings.py` lines 179-228 send the `django` logger at `INFO` to a console `StreamHandler`, so `django.request` writes `Not Found: <path>` for the canary's 404 to stderr |
| web-app-bridgy-fed | stdout | yes | Source: gunicorn 26.2.0 reads `GUNICORN_CMD_ARGS`; path-only format keeps OAuth `code=` out |
| web-app-checkmk | stdout, file `cmk/var/log/apache/access_log` (`checkmk_checkmk_data`) | yes | Image: site Apache `CustomLog … combined` with `"%r"`; site logrotate keeps 52 |
| web-app-chess | stdout | no | Only `DEBUG=koa-router`, about 14 debug lines per request (`@koa/router` `index.js`) |
| web-app-confluence | stdout, file `confluence_access.*.log` (`confluence_logs`) | yes | Image: AccessLogValve `"%r"`, daily files; the role sets `maxDays` 14 and the pattern `"%m %U %H"` (no query, no Referer) |
| web-app-dashboard | stdout | yes | Image: `app.py` Flask `app.run`, werkzeug logs each request to stderr |
| web-app-decidim | stdout | yes | Image: `production.rb:57-58` logs to STDOUT when `RAILS_LOG_TO_STDOUT` is present; the role sets `true` |
| web-app-discourse | stdout, host path `<log_dir>/nginx/access.log` | yes | Source: `nginx.sample.conf:44` `access_log /var/log/nginx/access.log log_discourse` (`"$request"`); `web.template.yml:330-343` rotates daily, keeps 7 |
| web-app-docs | stdout | yes | `SimpleHTTPRequestHandler` without a `log_message` override logs each request to stderr |
| web-app-erpnext | stdout | yes | The `frontend` nginx owns the port; the image links its access log to stdout |
| web-app-espocrm | stdout | yes | Apache image on php:apache; the logger path only moves the app log |
| web-app-fediwall | stdout | yes | Official nginx image, static files only |
| web-app-fider | stdout | yes | Image and `v0.42.0` source: `setup.go:112` logs `<method> <url> finished with <status>` at the default `INFO` (`env.go:92`) |
| web-app-flowise | stdout | no | Stdout only, no file collection: its logs reach Wazuh through stdout, so a `LOG_PATH` file would duplicate them, and its volume path under `/root` is not writable by `node` ([#4131](https://github.com/infinito-nexus/core/issues/4131)); the request log only covers `/api/v1` |
| web-app-friendica | stdout | yes | `apache2-foreground` on php:apache; the syslog logger only moves the app log |
| web-app-funkwhale | stdout | yes | The `front` nginx owns the port; its config sets no `access_log` |
| web-app-fusiondirectory | stdout, file `*access.log` (`fusiondirectory_logs`) | yes | Image: `standard` format `"$request_uri"`; image logrotate keeps 7 days |
| web-app-gitea | stdout | yes | `GITEA__log__MODE=console` at Info; the router logs each request |
| web-app-gitlab | stdout | yes | Image: `/scripts/start-workhorse` `GITLAB_WORKHORSE_LOG_FILE=${GITLAB_WORKHORSE_LOG_FILE:-stdout}` with the labkit access logger |
| web-app-hermes | stdout, file `logs/agent.log` (`hermes_hermes_data`) | yes | Image: aiohttp `"%r"` into `agent.log` at INFO; RotatingFileHandler 5 MB x 3 |
| web-app-homeassistant | stdout | no | aiohttp's fixed format logs `%r` with the query; filters can only drop lines (`logger/__init__.py`) |
| web-app-hugo | stdout | yes | Final stage is the official nginx image |
| web-app-jellyfin | stdout | no | Path-only needs a Serilog ExpressionTemplate in `logging.json`, not verified live; the default template logs `{QueryString}` |
| web-app-jenkins | stdout | yes | Image `jenkins.sh:50-55` passes `JENKINS_OPTS`; winstone `SimpleAccessLogger` logs the path without the query to `/dev/stdout`; the role uses the `common` format, so no Referer or User-Agent |
| web-app-jira | stdout, file `access_log.*` (`jira_logs`) | yes | Image: AccessLogValve `"%m %U%q %H"`, daily files; the role sets `maxDays` 14 and the pattern `"%m %U %H"` (no query, no Referer) |
| web-app-jitsi | stdout | yes | Image: `/defaults/nginx.conf` `access_log /dev/stdout jitsi_log;`, rendered on every start |
| web-app-joomla | stdout | yes | Apache image on php:apache |
| web-app-keycloak | stdout | yes | Image: `KC_HTTP_ACCESS_LOG_ENABLED`, pattern `%h %t "%m %R %H" %s %b`; `%R` is the path without the query |
| web-app-kix | stdout | yes | Image: `nginx.conf` `access_log /var/log/nginx/access.log main;`, `access.log -> /dev/stdout` |
| web-app-lam | stdout | yes | Image: `other-vhosts-access-log.conf:2` `CustomLog ... other_vhosts_access.log vhost_combined`, linked to `/dev/stdout` |
| web-app-listmonk | stdout | no | No HTTP request log |
| web-app-littlejs | stdout | yes | Official nginx image, static files only |
| web-app-magento | stdout | yes | Image: `nginx.conf` `access_log /var/log/nginx/access.log main;`, `access.log -> /dev/stdout` |
| web-app-mailu | stdout | yes | Image: `/conf/nginx.conf` `access_log /dev/stdout combined if=$loggable;` |
| web-app-mastodon | stdout | yes | `rails s` with `RAILS_LOG_LEVEL=debug` logs each request path |
| web-app-matomo | stdout | yes | Apache image on php:apache |
| web-app-mattermost | stdout | no | No per-request log |
| web-app-mediawiki | stdout | yes | Apache image on php:apache |
| web-app-meta | stdout | yes | Image: `nginx.conf` `access_log /var/log/nginx/access.log main;`, `access.log -> /dev/stdout` |
| web-app-mini-qr | stdout | yes | `serve` without `--no-request-logging` |
| web-app-mobilizon | stdout | yes | Image: Endpoint calls `Plug.Logger` at `:info` (`GET <request_path>`, `Sent <status>`); the role logs at `info` |
| web-app-moodle | stdout | yes | The nginx sidecar owns the port; its `conf.d` sets no `access_log` |
| web-app-n8n | stdout | no | No per-request log |
| web-app-navigator | stdout | yes | `CMD ["python", "app.py"]` (Dockerfile line 25 of `kevinveenbirkenbach/infinito-presentation` `master`) starts Flask's `app.run` (`app.py` line 111), whose werkzeug server logs each request to stderr |
| web-app-nextcloud | stdout | yes | The nginx proxy owns the port; `access_log /proc/self/fd/1` |
| web-app-odoo | stdout | yes | `log_level = info` without `logfile`; werkzeug logs each request to stderr |
| web-app-openbao | stdout | no | The audit device records only `/v1` API requests |
| web-app-openclaw | stdout | no | Image: `handleRequest` answers an unmatched path with 404 and logs nothing |
| web-app-opencloud | stdout | yes | `OC_LOG_LEVEL=info`; the proxy writes an access line per request |
| web-app-openpost | stdout | yes | `v7.42.2` source: `main.go:260-282` logs `http_request` with `path` per request on the stdout JSON logger (`main.go:136`) |
| web-app-openproject | stdout | no | Image: `Caddyfile.erb` has no `log` directive |
| web-app-opentalk | stdout | yes | Image: `default.conf.template:14` `access_log /dev/stdout main;` |
| web-app-openwebui | stdout | yes | uvicorn with its default access log |
| web-app-peertube | stdout | yes | `log_http_requests: true` in the image's production config |
| web-app-penpot | stdout | yes | Image: `nginx.conf.template:44` `access_log /dev/stdout penpot_upstream;` |
| web-app-pgadmin | stdout | yes | gunicorn with `--access-logfile -` from the image entrypoint |
| web-app-phpldapadmin | stdout | no | `CADDY_SERVER_EXTRA_DIRECTIVES=log` logs the URI with its query, OIDC `code=` included |
| web-app-phpmyadmin | stdout | yes | Apache image on php:apache |
| web-app-pihole | stdout | no | `debug.webserver` also traces Host header and IP into an unrotated `webserver.log` (`civetweb.c:248`) |
| web-app-pixelfed | stdout | yes | Caddy JSON access log on stdout |
| web-app-postmarks | stdout | yes | `server.js` line 117 of `ckolderup/postmarks` `main` mounts `simpleLogger`, which `console.log`s `<method>:<url> <status>` for every request (`src/util.js` line 138) |
| web-app-pretix | stdout, file `access.log` (`pretix_logs`), host-rotated | yes | Source v2026.10.0: `nginx.conf` `"$request"`; nothing rotates in the image |
| web-app-prometheus | stdout | no | No HTTP request log |
| web-app-roulette-wheel | stdout | no | Source: `start` is `webpack-dev-server`, which logs no requests |
| web-app-semaphore | stdout | no | Image: no request logger compiled in, no access-log option |
| web-app-shopware | stdout | yes | Image: `Caddyfile:3` `log` in site `:8000`; supervisord sends Caddy to stderr |
| web-app-snipe-it | stdout, file `access.log` (`snipe-it_logs`), host-rotated | yes | Image: `default.conf:16` `CustomLog … combined`; no cron runs the image's logrotate |
| web-app-socialhome | stdout | no | Image: `app.py` raises `aiohttp.access` to `WARNING` |
| web-app-stalwart | stdout, file `stalwart.log` (`stalwart_data`), host-rotated | no | `http.request-url` is a debug event (`trc` `enums_impl.rs:4248`); the tracer logs at info |
| web-app-suitecrm | stdout | yes | php:apache with `apache2-foreground` |
| web-app-taiga | stdout | yes | The nginx gateway owns the port; its config sets no `access_log` |
| web-app-weblate | stdout | yes | Image: `nginx.conf` `access_log /var/log/nginx/access.log;`, `access.log -> /dev/stdout` |
| web-app-wordpress | stdout | yes | Apache image on php:apache |
| web-app-xwiki | stdout, file `localhost_access_log.*.txt` (`xwiki_logs`) | yes | Image: `server.xml:155-157` AccessLogValve `"%r"`; the role's Dockerfile adds `maxDays` 14 and sets the pattern `"%m %U %H"` (no query) |
| web-app-yourls | stdout | yes | Apache image on php:apache |
| web-app-zammad | stdout | yes | Image: the `zammad-nginx` entrypoint rewrites `zammad.access.log` to `/dev/stdout` |
| web-svc-api | stdout | yes | `uvicorn.run` without `access_log=False` |
| web-svc-collabora | stdout | yes | Image: level `warning` (`coolwsd.xml:170`); an unknown path logs `WRN Unknown resource:` with the request |
| web-svc-coturn | stdout | yes | The nginx sidecar owns the port; no `access_log off` |
| web-svc-git-webhook | stdout | yes | Logs each delivery to stdout |
| web-svc-libretranslate | stdout | yes | Image: gunicorn reads `GUNICORN_CMD_ARGS`; path-only format `%(U)s` (`PATH_INFO`) |
| web-svc-logout | stdout | yes | Image: gunicorn 27.0.1 reads `GUNICORN_CMD_ARGS`; path-only format keeps `id_token_hint` out |
| web-svc-onlyoffice | stdout, file `documentserver/nginx.access.log` (`onlyoffice_logs`) | yes | Image: `ds-common.conf:26` JSON `"uri":"$uri"`, on by default (`NGINX_ACCESS_LOG=true`); image logrotate keeps 30 |
| web-svc-seaweedfs | stdout | no | No `-s3.auditLogConfig` and no `-v` |
| web-svc-simpleicons | stdout | no | `DEBUG=router` logs `req.url` with the query (`router` `index.js`), and express is unpinned |
| web-svc-translate | stdout | yes | uvicorn without `--no-access-log` |
| web-svc-xmpp | stdout | no | `ejabberd_http` logs requests only at debug |

## Custom ruleset

Every role in the inventory that opts in with a `services.wazuh.rule_block` may ship `files/wazuh/decoders.xml` and `files/wazuh/rules.xml`; both are optional.
The deploy copies them as `<entity>_decoders.xml` and `<entity>_rules.xml` into `ruleset/decoders` and `ruleset/rules` under the instance directory, deletes files of roles that no longer opt in, and mounts that directory read-only at `/var/ossec/infinito`, which `ossec.conf` loads through its own `<decoder_dir>` and `<rule_dir>`.
The mount sits outside every path the image seeds or overwrites at start, so the deploy alone decides which files are active; the default ruleset and `etc/rules/local_rules.xml` stay untouched.
Before the manager restarts, the deploy checks that the `wazuh` user can read every file and runs `wazuh-analysisd -t`. If either fails, the previous files are restored, the manager keeps running on its loaded ruleset, and the deploy fails with the test output.
If a step fails after the manager has already restarted onto the new files, the previous files are restored, the manager is restarted again onto them, and the deploy fails.
The previous files are a snapshot taken at the start of each ruleset run and removed at its end. It lives in `/var/lib/infinito/web-app-wazuh/ruleset.previous` (`DIR_VAR_LIB`, root-only, `0700`), outside the compose tree, so the agent's file integrity monitoring of `DIR_COMPOSITIONS` does not report it on every deploy and the compose tree needs no FIM exclusion that could hide other files.

### Base decoders, base rules and canary

The deploy renders the base files into `ruleset/base/decoders` and `ruleset/base/rules`, which `ossec.conf` lists before the app directories, so every parent exists before an app file refers to it.
For each collected tag (the role's `application_id`, set as the journald `tag` by `sys-svc-container`) the base holds a parent decoder `infinito-<entity>` that matches `program_name` exactly; for each role with a rule block also a level 0 parent rule with the block's first ID.
A role's `decoders.xml` holds only children with `<parent>infinito-<entity></parent>`; its `rules.xml` holds only rules chained by `<if_sid>` or `<if_matched_sid>` to IDs inside its own block.

After every deploy, `wazuh-logtest -U` sends one canary line per tag of the reserved tags and the roles with rules, `<tag>[1]: INFINITO_WAZUH_CANARY deploy`, through the running manager and requires canary rule `100110` at level 3 (the alert threshold) with the tag's parent decoder.
The reserved tags `infinito-selftest`, `infinito-deploy` (deploy markers) and `infinito-fim` (FIM who-data state) always take part, so the check also runs while no role opts in. A canary that does not fire fails the deploy and rolls the ruleset back.

### Rule IDs

Custom rules use the Wazuh range 100000-120000:

| Range | Use |
|---|---|
| 100000-100099 | Reserved: Wazuh examples, `etc/rules/local_rules.xml` uses 100001 |
| 100100-100999 | Base: parents `100100` self-test, `100101` deploy markers, `100102` FIM who-data state; `100110` canary; `100120`/`100121` deploy start/end; `100130`/`100131` who-data unavailable/unknown; `100160` GitHub settings check parent, `100161` settings drift, `100162` unexpected `pull_request_target` workflow, `100163` settings check failed; `100170` deployed code check parent, `100171` unverified commit, `100172` commit not on the default branch, `100173` modified tracked file, `100174` deployed code check failed |
| 101000-118999 | App blocks of 100 IDs; the first ID is the central parent rule, the last four are the central Docker attribution rules (see below) |
| 119000-119999 | Tests and drills, never shipped |

A role opts in by declaring its block start in `meta/services.yml`, and sets nothing else unless it differs:

```yaml
wazuh:
  rule_block: 101000
```

The rest is derived, so it is not written: the agent collects the role on every host it runs on, the entry is never shared, so it never pulls the Wazuh stack into a deploy, and the canary covers the role when it publishes `services.<entity>.ports.local.http`. A role adds `host_log_files` for host paths and `canary: false` for a port that logs no requests; a variant that co-deploys the stack sets `enabled: true` and `shared: true` in `meta/variants.yml`.

The lint `tests/lint/ansible/services/test_wazuh.py` fails on a missing block, a block outside 101000-118999, overlapping blocks, a rule ID outside its own block, on its parent ID or on one of the four reserved Docker IDs, a rule without a chain into its own block, and a decoder with a foreign parent.

The lint `tests/lint/ansible/services/test_wazuh.py` checks the tag of every collected role, which is its `application_id`. The tag must not be one of the tags the agent or the ruleset reserves (`RESERVED_TAGS` in `utils/roles/applications/wazuh/__init__.py`: the self-test, deploy-marker and FIM tags, `systemd-journald`, `sshd`, `sshd-session`, `sudo` and `dockerd`), must not contain `systemd`, which Wazuh's default decoder claims, and no two collected roles may share an entity, which names their base decoder; the Docker attribution rules still match the compose project, the entity. The agent reads its system tags and the container `_COMM` from the same helper through the `wazuh_ruleset` lookup. A tag that one of Wazuh's other default decoders claims cannot be linted, because the default ruleset is not in this repository; the per-tag logtest canary then fails the deploy, since it requires the tag's own parent decoder.

### OWASP Top 10:2025

[files/wazuh/owasp.yml](files/wazuh/owasp.yml) maps each OWASP Top 10:2025 category to the rules that detect it, and every mapped rule carries the group `owasp_2025_<category>` (for example `owasp_2025_a07` for authentication failures), so the dashboard filters alerts by category. A06 (Insecure Design) leaves no event of its own and names that reason instead of a rule. The lint [test_wazuh.py](../../tests/lint/ansible/services/test_wazuh.py) fails a category that is missing or maps no rule without a reason, a listed rule that does not exist, lacks its group or has no logtest sample, and a rule whose OWASP group its category does not list. A new app rule that detects an OWASP category adds its ID to the mapping and the group to the rule.

### Docker attribution

The agent's Docker listener reports container events (start, stop, die, OOM, exec) as JSON. For every opted-in app the base rules add four rules at the top of its block, so its container events carry the app's name and alert at level 5 (`WAZUH_DOCKER_APP_LEVEL`) under the `infinito_docker` group and the app's own group:

| ID | Matches |
|---|---|
| block + 99 | A container event of Wazuh's `docker` group whose compose project label (`docker.Actor.Attributes.com.docker.compose.project`) is the app's entity name |
| block + 98 | The same for the swarm stack label (`docker.Actor.Attributes.com.docker.stack.namespace`) |
| block + 97 | Level 0: a health-check exec of the app, child of the two above |
| block + 96 | Level 7 (`WAZUH_DOCKER_OOM_LEVEL`): an OOM kill in one of the app's containers, child of the two above |

The OOM rule (block + 96) is proven by the logtest samples only: in the Docker-in-Docker dev stack the kernel kills the process but Docker emits no `oom` event, so the live event is re-checked on a real host in step 2.8.

The app is identified by its label, never by its container name. Apart from the OOM kill, the attribution rule replaces Wazuh's per-action level (for example 7 for kill and die) with one level for all of the app's container events.

A health-check exec is `exec_create` or `exec_start` with exactly one of the commands the app's health checks run, and `exec_die`, which names no command and ends every health check, so it stays below the alert level; a real `docker exec` is already reported by its `exec_create` and `exec_start`. The deploy reads the commands from the app's rendered `compose.yml` on its host, the way Docker reports them (`CMD` arguments joined, `CMD-SHELL` through `/bin/sh -c`). Any other `docker exec` in the app's containers alerts, including the execs the app's own deploy runs. An app whose compose file does not exist yet, because it deploys after this role, gets no health-check exception until the next deploy of this role; the deploy reports such apps.

Residual risk: an attacker who can run `docker exec` with exactly the health-check command line is not reported, and neither is the `exec_die` of any exec. A health check defined only in the image (`HEALTHCHECK` in the Dockerfile) is not in the compose file, so its execs alert.

For every opted-in app the deploy also sends generated Docker events through `wazuh-logtest`: start, die, a shell exec and `exec_die` with the compose label, an OOM kill with each label, a start with the swarm label, the app's first health-check command exactly and with a suffix, and a start of a foreign project that must stay on Wazuh's own rule `87903`.

### Samples

Each opted-in role ships `files/wazuh/samples.yml`, a list of events with the rule and level they must hit:

```yaml
- log: "user alice failed to log in"
  rule: 101001
  level: 5
- log: "unrelated message"
  rule: 101000
  level: 0
- log:
    - "user alice failed to log in"
    - "user alice failed to log in"
  rule: 101002
  level: 10
```

`log` is the message after the syslog header: the deploy prefixes every line with a header carrying the role's tag, so the role's own parent decoder is implied.
A negative or injection sample expects the role's parent rule (the block start) at level 0.
After the canary, it sends each sample through `wazuh-logtest -U <rule>:<level>:<decoder>` in its own session and fails the deploy, with the role, the sample and the logtest output, when one does not match; the rollback then restores the previous ruleset.
A sample whose `log` is a list is sent as one session and only its last line is checked, which is how `-U` reports.
Each sample costs about 2 s of deploy time: about 1.3 s for the logtest session itself, the rest for the Ansible loop item.
This role's own `files/wazuh/samples.yml` holds the samples of the reserved tags, the only ones that may use the base range; a sample there may name its tag in `program` (`infinito-deploy`, `infinito-fim`) and defaults to `infinito-selftest`.

The same lint checks that every sample's rule lies in the role's own block (the base range for this role), that `level` is an integer and `log` a single line, that a list has at least two lines and is used only for a correlation rule (`frequency`, `if_matched_sid`, `if_matched_group`), and that every rule ID in `rules.xml` has at least one sample.

## Features

- **Single-node Wazuh stack:** Manager, indexer, and dashboard at the versions pinned in [services.yml](./meta/services.yml).
- **Native OIDC login:** The dashboard signs users in against Keycloak's discovery endpoint, without an oauth2-proxy sidecar.
- **LDAP authorization:** LDAP group membership adds `backend_roles` to an already authenticated user and is never used to verify a password.
- **Three-tier RBAC:** Administrator, Security Analyst, and Read-only Auditor, declared in [rbac.yml](./meta/rbac.yml) and mapped onto OpenSearch security roles.
- **Wazuh API roles:** Security rules map the Administrator groups onto the Wazuh API `administrator` role and the Security Analyst and Read-only Auditor groups onto the API `readonly` role, so the dashboard's run_as requests carry the matching API permissions.
- **Generated credentials:** Every service account password and the manager cluster key come from [secrets.yml](./meta/secrets.yml).

## Auth flow

```mermaid
sequenceDiagram
    actor U as Browser (biber)
    participant D as wazuh.dashboard
    participant I as wazuh.indexer (OpenSearch Security)
    participant K as Keycloak
    participant L as LDAP (authz only)

    U->>D: GET / (no session)
    D->>I: forward request
    Note over I: basic_internal_auth_domain, order 0<br/>no Authorization header, falls through
    Note over I: openid_auth_domain, order 1, challenge true
    I-->>D: 401, redirect to Keycloak
    D-->>U: redirect to Keycloak login
    U->>K: submit credentials
    K-->>U: redirect back with auth code
    U->>D: callback with auth code
    D->>K: exchange code for tokens
    K-->>D: id_token, groups claim, full.path=true
    D->>I: authenticated request, bearer token
    Note over I: subject_key=preferred_username<br/>roles_key=groups maps to backend_roles
    I->>L: enrich backend_roles via ldap_authz_domain<br/>CN lookup, skips admin and kibanaserver
    L-->>I: additional backend_roles, if matched
    Note over I: roles_mapping.yml maps backend_roles<br/>to all_access, security_analyst, or readonly_auditor
    I-->>D: authorized response
    D-->>U: authenticated dashboard, RBAC-scoped
```

The internal `admin` and `kibanaserver` service accounts authenticate with HTTP basic auth against `internal_users.yml` and bypass OIDC and LDAP.
With `sso` disabled, these two accounts and the platform administrator (`internal_users.yml.j2` adds it only then) sign in at the dashboard's basic-auth form.
Besides `kibana_server`, the dashboard service account maps to `wazuh_dashboard_jobs`, which lets the dashboard's monitoring and statistics jobs check, create and write only `wazuh-monitoring-*` and `wazuh-statistics-*`.

## Login methods

Each mode offers exactly one sign-in entry, so [services.yml](./meta/services.yml) marks the `sso` key with `# nocheck: login-methods` (see [Login Methods](../../docs/contributing/design/iam/login.md)) instead of declaring `services.wazuh.login.method`:

- With `sso` on, `opensearch_security.auth.type: "openid"` in [opensearch_dashboards.yml.j2](./templates/config/opensearch_dashboards.yml.j2) sends every visitor to Keycloak; the dashboard renders no form.
- With `sso` off, the dashboard keeps its default basic-auth form for the internal accounts.
- The `ldap` service only adds `backend_roles` (`ldap_authz_domain`) and never verifies a password, so the stack has no LDAP sign-in.

Break-glass access while `sso` is on runs over HTTP basic auth against the indexer's `basic_internal_auth_domain` (order 0, `challenge: false`) with the internal `admin` account, for example `curl -k -u admin:<indexer_admin_password> https://<host>:<services.indexer.ports.local.http>/_plugins/_security/authinfo`; the indexer port is published on `DOCKER_BIND_HOST` only, so this path runs from the host, not from a browser.

## RBAC

| Role | OpenSearch role | `backend_roles` (OIDC) | `backend_roles` (LDAP) |
|---|---|---|---|
| Administrator | `all_access` | `/roles/web-app-wazuh/administrator` | `web-app-wazuh-administrator` |
| Security Analyst | `security_analyst` | `/roles/web-app-wazuh/security-analyst` | `web-app-wazuh-security-analyst` |
| Read-only Auditor | `readonly_auditor`, `kibana_read_only` | `/roles/web-app-wazuh/readonly-auditor` | `web-app-wazuh-readonly-auditor` |

- Grant a role by adding the user to the matching Keycloak group or LDAP group.
- A group change applies on the user's next request, because the indexer's auth cache is disabled.
- Only Administrators reach the OpenSearch Dashboards Security app.
- Every role lands on `/app/home` after login.

## Disaster recovery

[svc-bkp-volume-2-local](../svc-bkp-volume-2-local/) backs up 13 of the 16 Wazuh volumes.
`wazuh_manager_vd`, `wazuh_manager_vd_updater` and `wazuh_manager_var_multigroups` are `backup: false` in [volumes.yml](./meta/volumes.yml).

### Restore order

`recover volume` writes into an existing volume, so the stack is deployed before the restore, not after.
This is the order the recovery drill on 2026-10-25 tested:

1. Set `applications.web-app-wazuh.services.console.recovery: true` in the inventory and deploy `web-app-wazuh` as in [Quick Setup](#quick-setup). This creates the volumes, the certificates and a fresh, empty stack, without the dashboard.
2. Stop the three Wazuh containers:

   ```bash
   docker stop wazuh.dashboard wazuh.manager wazuh.indexer
   ```

3. Restore each backed-up volume from the newest generation. `--no-safety-backup` is correct here because the targets were just created and hold nothing; without it every restore first runs a full volume backup of the host.

   ```bash
   GEN=/var/lib/infinito/backup/<machine-hash>/backup-docker-to-local/<generation>
   HOST=<your-server>
   infinito administration recover volume "$GEN/wazuh_dashboard_config/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_dashboard_custom/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_indexer_data/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_active_response/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_agentless/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_api_configuration/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_etc/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_filebeat_etc/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_filebeat_var/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_integrations/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_logs/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_queue/files" "$HOST" --no-safety-backup
   infinito administration recover volume "$GEN/wazuh_manager_wodles/files" "$HOST" --no-safety-backup
   ```

   Run each line with `--preview` first to print the restore without running it.
   Restore volume by volume rather than with `recover full`, which also restores every other application's volumes in the generation.
4. Set `recovery` back to `false` and deploy `web-app-wazuh` again. It starts the stack, the dashboard included, on the restored volumes.

On the local stack, run the commands through `make compose-exec cmd="..."` and deploy with `make compose-deploy mode=update apps=web-app-wazuh`.

What the restore keeps:

- **Agents** reconnect with their existing keys, because `client.keys` comes back with `wazuh_manager_etc`; nothing re-enrols.
- **Security config** is not applied again: the digest marker in `wazuh_indexer_data` matches the security files, so `securityadmin.sh` is skipped.
- **Certificates** are regenerated once by the first deploy when the instance directory is gone; the restore deploy keeps them.

### Dashboard during recovery

Between the first deploy and the end of the restore deploy, the indexer holds no findings or only the ones the scanner rediscovers on its own, so a dashboard would show a clean or partial host. `services.console.recovery: true` therefore keeps the dashboard down for the whole recovery: in compose it moves to the `recovery` profile, which `compose up` never starts, and the deploy removes a running dashboard container; in swarm it runs zero replicas. Manager, indexer and agents run as usual, so the restore and the scanner proceed. The restore deploy sets it back to `false`, and the dashboard starts on the restored indexer, which answers with every finding at once; in the drill that was 13 to 14 minutes after the restore started.

### Vulnerability scanner state

`wazuh_manager_vd` holds the CVE feed (about 11 GB, downloaded again on demand) and the scanner's own state in `queue/vd`.
It is not backed up on purpose: after a restore the manager unpacks the feed again (about two minutes) and rebuilds `queue/vd`.

The scanner only reports packages that changed since its last scan.
If its state in `queue/vd` and the `wazuh-states-vulnerabilities-*` index ever drift apart, findings stay missing although the index exists and the scanner runs without errors.
Reset the scanner state to make it rescan every agent:

```bash
container exec wazuh.manager /var/ossec/bin/wazuh-control stop
container exec wazuh.manager rm -rf /var/ossec/queue/vd/inventory /var/ossec/queue/vd/state_track
container exec wazuh.manager /var/ossec/bin/wazuh-control start
```

This leaves the feed, the indexer mirror in `queue/indexer` and every volume in place.
The manager unpacks the feed again, then indexes the findings again within a few minutes.

The manager does not scan itself: `vulnerability-detection.disable_scan_manager=1` is Wazuh's default, so agent `000` never has findings.
## LDAP coverage

No Playwright scenario gates on `ldap`, and [services.yml](./meta/services.yml) exempts the flag from the Playwright service-flag check. The indexer configures LDAP only as `ldap_authz_domain`, which adds `backend_roles` to a user Keycloak or `internal_users.yml` already authenticated, so the stack has no LDAP-bind login to drive: with `sso` on every directory account signs in through Keycloak, which [files/playwright/test-rbac-roles.js](./files/playwright/test-rbac-roles.js) covers, and with `sso` off only the internal `admin` and `kibanaserver` accounts can sign in.

## Developer Notes

Variant matrix: [variants.yml](./meta/variants.yml). Service flags and image pins: [services.yml](./meta/services.yml). Credentials: [secrets.yml](./meta/secrets.yml). RBAC roles: [rbac.yml](./meta/rbac.yml).

Why some values in [vars/main.yml](./vars/main.yml) and the tasks look the way they do:

- **Credentials never in an argv.** `WAZUH_API_BEARER_CONFIG` and the API login in [02_agents.yml](./tasks/02_agents.yml) hand curl a config that bash's `printf` builtin writes into a process substitution, so the token and the password come from the container environment and never show up in the host's `ps` or in Docker's exec events. The agent registration keeps stdin free for its JSON body.
- **Logtest prefix.** `wazuh-logtest` predecodes a syslog line, so every sample gets `WAZUH_LOGTEST_PREFIX` (a fixed timestamp and the manager's host name) in front of `<program>[1]: `.
- **Cert owners.** `wazuh-indexer` and `wazuh-dashboard` run as `1000:1000`, the manager's `wazuh` user as `999:999`. Each service reads its `0400` certs only when it owns them.
- **Securityadmin marker.** The digest of the last applied security config lives in the indexer's data volume, next to the index it describes, so a fresh volume has no marker and always gets the config.
- **`authd.pass` mode `0400`.** The image copies `/wazuh-config-mount` into `/var/ossec` with a plain `cp -r` at start: a new file lands `root:root` with the mounted mode, an existing one keeps its own. `wazuh-authd` runs as root.
- **Certs in swarm.** Swarm ignores `depends_on`, so [tasks/certs/swarm.yml](./tasks/certs/swarm.yml) generates the certs before the stack deploys. In compose the manager waits for `certs_generator` to complete.
- **Ruleset file order.** Wazuh loads decoder and rule files in file-name order across all directories, and a file that sorts before the one defining its parent fails the whole ruleset ("Parent decoder name invalid"). The base files carry the `9000-` prefix, which sorts after Wazuh's own `0010-` to `0999-` files and before every app's `<entity>_*.xml`.
- **Canary host.** The canary goes to the app's published port on the host itself (`WAZUH_APP_CANARY_HOST`), because a host may not reach its own public domain. `0.0.0.0` is a bind address, not a target, so it becomes `127.0.0.1`.
- **Destructor scope.** The Playwright stage before the destructor hook loads each tested app's `vars/main.yml`, which outranks this role's vars for the rest of the play. The hook therefore pins `application_id: web-app-wazuh`, or every `WAZUH_*` variable would resolve against the last tested app.
- **Alert levels.** An unsupported provider setting raises level 3 (`WAZUH_GIT_SETTINGS_UNSUPPORTED_LEVEL`): low, but above 0, so it shows in the dashboard instead of looking checked. A commit that never reached the default branch raises level 12, above the other deployed-code findings, because it skipped review. journald's "Suppressed N messages" raises level 7: above the level-5 app errors, because one flooding container can get other apps' lines dropped (log-flood evasion), and below 8, because most suppressions are chatty containers. `87903` is Wazuh's own "Docker: Container started" rule; the Docker samples use it to prove that a foreign project is not attributed.
## Biber coverage

No `biber:` assertion pins the application role that [`meta/rbac.yml`](./meta/rbac.yml) offers biber: none checks a role-scoped element or the absence of an admin-scoped one, so the scenarios prove the non-admin sign-in but not the role it maps to. A follow-up tightens them.

## Further Resources

- [Wazuh Official Website](https://wazuh.com/)
- [Wazuh Documentation](https://documentation.wazuh.com/current/)
- [wazuh-docker GitHub](https://github.com/wazuh/wazuh-docker)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/3LsSm8JzVMq6n9iHGwMLUc)
