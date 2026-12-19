# Canary evidence: files the agent reads

Part of the [canary evidence](canary-evidence.md); the method and the image resolution are described there.

## Files the agent reads

The agent reads each file below through `log_files` on the volume (or `services.wazuh.host_log_files` for a host path) and sends every line as `<timestamp> <host> <application_id>: <line>` (`out_format`, Wazuh 4.14.11 `src/shared/mq_op.c:196`, `src/shared/log_builder.c:171`), so the canary decodes under the app's own parent decoder. A volume without `name:` is read as `<entity>_<key>`, the name compose gives it. A file nothing in the image rotates gets `log_rotate: true`, and the agent's logrotate drop-in (`copytruncate`, daily, max 100M, keep 7) bounds it.

### svc-cache-package

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/sonatype/nexus3:3.99.2-ubi` (mirror)
- Commands: `docker run --rm --entrypoint cat <image> /opt/sonatype/nexus/etc/jetty/jetty-requestlog.xml`; `docker run --rm --entrypoint sh <image> -c 'sed -n 70,95p /opt/sonatype/nexus/etc/logback/logback.xml'`
- Output: `<Arg>%{client}a - %{nexus.user.id}attr [%{responseTimestamp}attr] "%r" %s …</Arg>`; `<File>${karaf.data}/log/request.log</File>`, `TimeBasedRollingPolicy` `request-%d{yyyy-MM-dd}.log.gz`, `maxHistory 90`
- Collected: `log/request.log` on `package_cache_data` (mount `/nexus-data`). Canary: yes. Rotation: the app.

### web-app-checkmk

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/checkmk/check-mk-raw:2.4.0p43` (mirror)
- Commands: `docker run --rm --entrypoint sh <image> -c 'grep … CustomLog|LogFormat …; sed -n 1,40p …/skel/etc/logrotate.d/apache'`; `docker run --rm --entrypoint sh <image> -c 'grep -nE "cron|logrotate" /docker-entrypoint.sh; cat /omd/versions/default/skel/etc/cron.d/logrotate'`
- Output: `CustomLog ###ROOT###/var/log/apache/access_log combined` with `\"%r\"`; logrotate `*_log { rotate 52 … create }`; `/docker-entrypoint.sh:147: cron -f &`; daily `$OMD_ROOT/bin/logrotate`
- Collected: `cmk/var/log/apache/access_log` on `checkmk_checkmk_data` (mount `/omd/sites`, site `cmk`). Canary: yes. Rotation: the image.

### web-app-confluence and web-app-jira

- Images: `ghcr.io/infinito-nexus/core/mirror/docker.io/atlassian/confluence:10.2.18`, `…/atlassian/jira-software:11.3.12` (mirror)
- Commands: `docker run --rm --entrypoint sh <image> -c 'grep -n -B2 -A12 AccessLogValve /opt/atlassian/etc/server.xml.j2'`; `docker run --rm --entrypoint sh <jira image> -c 'grep -n "lower\|environ" /entrypoint_helpers.py'`
- Output: Confluence `directory="logs" prefix="confluence_access" suffix=".log" rotatable="true"`, pattern with `&quot;%r&quot;`, `maxDays="{{ atl_tomcat_access_logs_maxdays | default('-1') }}"`; Jira pattern `&quot;%m %U%q %H&quot;`, same `maxDays` default; `entrypoint_helpers.py:94` lowercases every environment variable into the template
- Collected: `confluence_access.*.log` on the new `confluence_logs` (`/opt/atlassian/confluence/logs`, empty in the image); `access_log.*` on the new `jira_logs` (`/opt/atlassian/jira/logs`, empty in the image). Canary: yes. Rotation: Tomcat; `ATL_TOMCAT_ACCESS_LOGS_MAXDAYS` from `ACCESS_LOG_DAYS` in [04_webserver.yml](../../../group_vars/all/04_webserver.yml) replaces the image's `-1` (keep forever).

### web-app-xwiki

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/xwiki:18.10.0-postgres-tomcat` (mirror; the first pull timed out, the retry worked)
- Commands: `docker run --rm --entrypoint sh <image> -c 'grep -n -A4 AccessLogValve /usr/local/tomcat/conf/server.xml; ls -la /usr/local/tomcat/logs'`; the role's substitution printed without writing: `docker run --rm --entrypoint sh <image> -c 'sed "s#…suffix=\".txt\"#…suffix=\".txt\" maxDays=\"14\"#" /usr/local/tomcat/conf/server.xml | grep -n -A2 AccessLogValve'`
- Output: `prefix="localhost_access_log" suffix=".txt"`, `pattern="%h %l %u %t &quot;%r&quot; %s %b"`, no `maxDays`; `logs` is empty; after the substitution `suffix=".txt" maxDays="14"`
- Collected: `localhost_access_log.*.txt` on the new `xwiki_logs` (`/usr/local/tomcat/logs`). Canary: yes. Rotation: Tomcat, with `maxDays` from `ACCESS_LOG_DAYS` added by the role's Dockerfile, which fails the build when the substitution does not land.

### web-app-hermes

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/nousresearch/hermes-agent:v2026.9.24` (mirror)
- Commands: `docker image inspect <image> --format '{{json .Config.Env}} {{json .Config.Volumes}}'`; `docker run --rm --entrypoint sh <image> -c 'sed -n 225,250p /opt/hermes/hermes_logging.py'`
- Output: `HERMES_HOME=/opt/data`; `("agent.log", level, max_bytes, backups, None)` with `max_bytes = … or 5 MB`, `backups = … or 3`; aiohttp `LOG_FORMAT = '%a %t "%r" …'`
- Collected: `logs/agent.log` on `hermes_hermes_data` (mount `/opt/data`). Canary: yes. Rotation: the app.

### web-app-pretix

- Source: `pretix/pretix` `v2026.10.0` (`deployment/docker/nginx.conf:20,29`, `log_format private '[$time_local] $host "$request" …'`, `access_log /var/log/nginx/access.log private;`)
- Commands: `grep -rnE "ln -s|/dev/stdout|logrotate|cron" roles/web-app-pretix/files/Dockerfile <clone>/Dockerfile <clone>/deployment/docker/supervisord/ <clone>/deployment/docker/pretix.bash`
- Output: no link to `/dev/stdout`, no logrotate; `cron` only as `pretix cron`
- Collected: `access.log` on the new `pretix_logs` (`/var/log/nginx` only). Canary: yes. Rotation: the host (`log_rotate: true`).

### web-app-snipe-it

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/snipe/snipe-it:v8.8.6-alpine` (mirror)
- Commands: `docker run --rm --entrypoint sh <image> -c 'ls /etc/logrotate.d /etc/periodic/daily; grep -nE "cron|logrotate" /startup.sh; ls -la /var/log/apache2'`
- Output: `/etc/logrotate.d/apache2` exists, `/etc/periodic/daily` is empty, `/startup.sh` starts no cron, `/var/log/apache2` is an empty directory
- Collected: `access.log` on the new `snipe-it_logs` (`/var/log/apache2`). Canary: yes. Rotation: the host (`log_rotate: true`).

### web-app-fusiondirectory

- Image: `nfrastack/fusiondirectory:1.5` (upstream; no mirror)
- Commands: `docker run --rm --entrypoint sh <image> -c 'sed -n 18,31p /container/data/nginx/templates/server/http-log_formats.template; grep -n "NGINX_LOG" /container/defaults/10-nginx'`; `docker run --rm --entrypoint sh <image> -c 'sed -n 1420,1472p /container/functions/10-nginx | grep …; grep -n "LOGROTATE_RETAIN" …'`
- Output: `log_format standard … '"$request_uri" ' …`; `NGINX_LOG_ACCESS_PATH=${NGINX_LOG_ACCESS_PATH:-"/logs/nginx/"}`, `NGINX_LOG_ACCESS_FILE=…"access.log"`; the file is `<site>-access.log` or `access.log`; `create_logrotate "nginx-access-${_sitename}" …`; `CONTAINER_ENABLE_LOGROTATE` default `TRUE`, `LOGROTATE_RETAIN_DAYS="7"`, cron `59 23 * * *`; `/logs` does not exist in the image
- Collected: `*access.log` on the new `fusiondirectory_logs` (`/logs/nginx`). Canary: yes. Rotation: the image.

### web-svc-onlyoffice

- Image: `onlyoffice/documentserver:10.0.0` (upstream; no mirror)
- Commands: `docker run --rm --entrypoint sh <image> -c 'sed -n 10,32p …/includes/http-common.conf; cat /etc/logrotate.d/ds.conf; grep -n cron /app/ds/run-document-server.sh; grep -n -A8 "update_nginx_settings()" /app/ds/run-document-server.sh'`; `docker run --rm --entrypoint sh <image> -c 'sed -n 672,690p /app/ds/run-document-server.sh; grep -n NGINX_ACCESS_LOG /app/ds/run-document-server.sh'`
- Output: `ds-common.conf:26` `access_log /var/log/onlyoffice/documentserver/nginx.access.log ds_access if=$ds_access_loggable;`; `log_format ds_access escape=json … '"uri":"$uri",'`; the map skips only successful static and health reads (`default 1`); `NGINX_ACCESS_LOG=${NGINX_ACCESS_LOG:-true}` (line 38) and `ds-common.conf` is switched off only when it is not `true` (lines 674-676); `ds.conf` `nginx.access.log { daily rotate 30 … copytruncate }`; `service cron start` (line 834)
- Collected: `documentserver/nginx.access.log` on `onlyoffice_logs` (`/var/log/onlyoffice`). Canary: yes. Rotation: the image.

### web-app-discourse

- Source: `discourse/discourse_docker` `aa8ac22` `templates/web.template.yml` and `discourse/discourse` `v2026.11.0` `config/nginx.sample.conf` (the image is built locally by the launcher)
- Commands: `curl -sS -H "Accept: application/vnd.github.raw" "https://api.github.com/repos/discourse/discourse_docker/contents/templates/web.template.yml?ref=aa8ac22…"`, likewise for `nginx.sample.conf`
- Output: `web.template.yml:138` `cp $home/config/nginx.sample.conf /etc/nginx/conf.d/discourse.conf`; `nginx.sample.conf:32` `log_format log_discourse '… "$request" …'`, `:44` `access_log /var/log/nginx/access.log log_discourse;`; `web.template.yml:330-343` `/var/log/nginx/*.log { daily rotate 7 … }`
- Repo: the launcher binds `/var/log` to `services.discourse.log_dir` on the host (`templates/config.yml.j2`).
- Collected: host path `<log_dir>/nginx/access.log` (`services.wazuh.host_log_files`). Canary: yes. Rotation: the image.

### web-app-stalwart

- Source: `stalwartlabs/stalwart` `v1.2.4` (image `stalwartlabs/stalwart:v1.2.4` local)
- Commands: `git clone --depth 1 --branch v1.2.4 https://github.com/stalwartlabs/stalwart.git`; `curl … contents/crates/common/src/telemetry/tracers/log.rs?ref=v1.2.4`
- Output: Log tracer fields `path, prefix, rotate, …` (`crates/registry/src/schema/structs.rs:7626-7639`), default `prefix: "stalwart.log"`, `rotate: Daily` (`structs_impl.rs:86971-86985`); file name `{prefix}.YYYY-MM-DD`, or `{prefix}` for `never` (`log.rs:172-192`); no retention field and no code that deletes old files (`newest_first`, `log.rs:224-238`, only serves the log viewer); `http.request-url` is `Level::Debug` (`crates/trc/src/event/enums_impl.rs:4248`) and the tracer logs at info
- Repo: `tasks/tracing.yml` sets `path`, `prefix` (`stalwart.log`) and `rotate` (`never`) from `services.stalwart.log`.
- Collected: `stalwart.log` on `stalwart_data`. Canary: no, request URLs are debug-level. Rotation: the host (`log_rotate: true`), because Stalwart never deletes its own files.

### web-app-flowise

- Source: `FlowiseAI/Flowise` `flowise@3.1.4`; image `node:24-slim` (`ghcr.io/infinito-nexus/core/mirror/docker.io/node:24-slim`)
- Commands: `git clone --depth 1 --branch flowise@3.1.4 https://github.com/FlowiseAI/Flowise.git`; `docker run --rm --entrypoint sh <node image> -c 'ls -ld /root; id node'`
- Output: `packages/server/src/utils/config.ts:10` `dir: process.env.LOG_PATH ?? path.join(__dirname, '..', '..', 'logs')`; `logger.ts:92-95` logs only `/api/v1/`; `LocalStorageProvider.ts:353-391` writes `server-requests.log.jsonl` without any limit and hourly `server.log.*` without `maxFiles`; `/root` is `drwx------ root root`, the container runs as `node` (uid 1000)
- Collected: stdout only, no file collection. Its logs reach Wazuh through stdout, so a `LOG_PATH` file would duplicate them, and its volume path `flowise_data` (`/root/.flowise`) is not writable by `node`, because `node` cannot enter `/root` ([#4131](https://github.com/infinito-nexus/core/issues/4131)). Canary: no, only `/api/v1` is logged.

