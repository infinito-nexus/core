# Canary evidence: image checks

Part of the [canary evidence](canary-evidence.md); the method and the image resolution are described there.

## Image checks

### web-app-akaunting

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/akaunting/akaunting:3.1.21` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config.Entrypoint}} {{json .Config.Cmd}}'`
  - `docker run --rm --entrypoint grep <image> -nE 'apache|exec|log' /usr/local/bin/akaunting.sh`
  - `docker run --rm --entrypoint ls <image> -la /var/log/apache2`
  - `docker run --rm --entrypoint grep <image> -rnE 'CustomLog|ErrorLog|APACHE_LOG_DIR' /etc/apache2`
  - `docker run --rm --entrypoint ls <image> -la /etc/apache2/sites-enabled /etc/apache2/conf-enabled`
- Output:
  - `["/usr/local/bin/akaunting.sh"] ["--start"]`
  - `61: exec docker-php-entrypoint apache2-foreground`
  - `access.log -> /dev/stdout`
  - `/etc/apache2/sites-available/000-default.conf:21: CustomLog ${APACHE_LOG_DIR}/access.log combined` (the only enabled site)
- Repo: `meta/volumes.yml` line 14 mounts only `zz-infinito-hardening.ini`; nothing over the Apache config or log directory.
- Verdict: canary declared. The combined format writes `"GET /INFINITO_WAZUH_CANARY-… HTTP/1.1" 404` to stdout.

### web-app-baserow

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/baserow/baserow:3.0.0` (mirror; the role's image builds on it)
- Commands:
  - `docker image inspect <image> --format '{{json .Config.Entrypoint}} {{json .Config.Cmd}}'`
  - `docker run --rm --entrypoint cat <image> /baserow/caddy/Caddyfile`
  - `docker run --rm --entrypoint grep <image> -rn -E "CADDY_GLOBAL_CONF|program:webfrontend|nuxt|command=" ...`
  - `docker run --rm --entrypoint grep <image> -rlE "morgan|access_log|accessLog" /baserow/web-frontend/.output/server --include=*.mjs`
- Output:
  - `["/baserow.sh"] ["start"]`
  - the Caddyfile has no `log` directive; the global block is only `{$BASEROW_CADDY_GLOBAL_CONF}` (empty, `default_baserow_env.sh:37`), and the canary path ends in `reverse_proxy {$PRIVATE_WEB_FRONTEND_URL:localhost:3000}`
  - `supervisor.conf:27`: the Nuxt server `node ... .output/server/index.mjs`; no request logger in `.output/server`
- Repo: `files/Dockerfile` adds only `infinito_sso.py` and a `urls.py` patch; no Caddy or log override.
- Verdict: skipped. Caddy logs no access lines without `log`, and the Nuxt server has no request logger.

### web-app-chess

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/kevinveenbirkenbach/fedi-chess:v1.2.2` (mirror)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint cat <image> /app/src/server.ts /usr/local/bin/docker-entrypoint.sh`
  - `docker run --rm --entrypoint sed <image> -n 30,70p /app/src/front/index.ts`
- Output:
  - `["dumb-init","--"] ["docker-entrypoint.sh"]`, which runs `exec node tools/server.js`; `server.ts` logs only `Listening on port ${desc}`
  - `front/index.ts`: Koa with a `Cache-Control` middleware and the router; the error handler logs only `err.status > 499`
- Verdict: superseded, see the later checks below.

### web-app-dashboard

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/kevinveenbirkenbach/port-ui:2.3.0` (mirror; the role's image builds on it)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint sed <image> -n -e 20,35p -e 205,220p /app/app.py`
- Output:
  - Cmd `["python","app.py"]`
  - `app.py:27: logging.basicConfig(level=logging.DEBUG)`, `app.py:211: app.run(debug=..., host=FLASK_HOST, port=FLASK_PORT, use_reloader=False)`
- Repo: `files/Dockerfile` only copies `i18n-content/`; no command override.
- Verdict: canary declared. The werkzeug server logs `"GET <path> HTTP/1.1" 404` to stderr.

### web-app-decidim

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/decidim/decidim:0.31.6` (mirror; the role's image builds on it)
- Commands:
  - `docker run --rm --entrypoint grep <image> -nE "log|LOG" /code/config/environments/production.rb`
- Output:
  - `production.rb:57: if ENV["RAILS_LOG_TO_STDOUT"].present?`, `:58: config.logger = ActiveSupport::Logger.new(STDOUT)`, `:79: config.log_level = ENV.fetch("RAILS_LOG_LEVEL", "info")`
  - `docker run --rm --entrypoint sh <image> -c 'pwd; sed -n 45,85p /code/config/environments/production.rb; ls -la /code/log; grep -rn "logger\|log_level\|RAILS_LOG" /code/config/application.rb /code/config/initializers'`
  - `docker run --rm --entrypoint sh <image> -c 'grep -nE "^    rails \(|^    railties \(" /code/Gemfile.lock; grep -nE "stdout_redirect|log" /code/config/puma.rb; ls -la /app'`
- Output:
  - `production.rb:57-61`: `if ENV["RAILS_LOG_TO_STDOUT"].present?` sets `config.logger = ActiveSupport::Logger.new(STDOUT)` (tagged); `:79: config.log_level = ENV.fetch("RAILS_LOG_LEVEL", "info")`
  - Rails `7.2.2.2`; working directory `/code`; `/code/log` holds only `.keep` and an empty `development.log`; no initializer sets a logger, and `config/puma.rb` has no `stdout_redirect`
  - `ls: cannot access '/app': No such file or directory`
- Repo: `templates/env.j2` line 4 sets `RAILS_LOG_TO_STDOUT=true`, as the role's first commit `73e74d0caf` did. `1055b41d1a` had changed it to the debug mode flag rendered lower-case, which renders the non-empty `false` and so had the same effect through `.present?`. `templates/compose.yml.j2` line 16 runs puma.
- Verdict: canary declared. Rails logs `Started GET "/INFINITO_WAZUH_CANARY-…"` to stdout.
- Log files: none. With `config.logger` set, Rails writes no `log/production.log`; without it, Rails 7.2 would write `/code/log/production.log`. The role's `logs` volume mounts at `/app/log` (`meta/volumes.yml`), a path the image does not have, so it would hold no file either way. The `log_files: [production.log]` entry on that volume is therefore dropped.

### web-app-fider

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/getfider/fider:v0.42.0` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config}}'`
  - `docker run --rm --entrypoint grep <image> -aoE '.{0,40}finished with.{0,60}|LOG_LEVEL[^"]{0,40}|LOG_REQUESTS.{0,40}' /app/fider`
  - `curl -sS https://raw.githubusercontent.com/getfider/fider/v0.42.0/app/middlewares/setup.go` (likewise `app/cmd/routes.go`, `app/pkg/env/env.go`)
- Output:
  - `"Cmd":["/bin/sh","-c","./fider migrate && ./fider"]`
  - `@{HttpMethod:magenta} @{URL:magenta} finished with @{StatusCode:magenta} in @{ElapsedMs:magenta}ms (@{State})` and `LOG_LEVEL,default=INFO` (in the binary)
  - `setup.go` lines 91 and 112: `log.Infof(c, "@{HttpMethod:magenta} @{URL:magenta} started"` / `... finished with @{StatusCode:magenta}`
  - `routes.go` lines 24-32: `r.NotFound(...)` runs `middlewares.WebSetup()`, so a 404 is logged as well
  - `env.go` lines 92-94: `LOG_LEVEL,default=INFO`, `LOG_CONSOLE,default=true`
- Repo: `templates/env.j2` sets no `LOG_*`.
- Verdict: canary declared.

### web-app-gitlab

- Image: `ghcr.io/infinito-nexus/core/mirror/registry.gitlab.com/gitlab-org/build/cng/gitlab-workhorse-ce:v19.6.3` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config.Entrypoint}} {{json .Config.Cmd}} {{json .Config.Env}}'`
  - `docker run --rm --entrypoint cat <image> /scripts/start-workhorse`
  - `docker run --rm --entrypoint cat <image> /scripts/entrypoint.sh`
  - `docker run --rm --entrypoint grep <image> -aoE '.{0,30}"(access|uri)".{0,30}|AccessLogger.{0,30}' /usr/local/bin/gitlab-workhorse`
- Output:
  - `["/scripts/entrypoint.sh"] ["/scripts/start-workhorse"]`
  - `export GITLAB_WORKHORSE_LOG_FILE=${GITLAB_WORKHORSE_LOG_FILE:-stdout}`, `exec gitlab-workhorse -logFile ${GITLAB_WORKHORSE_LOG_FILE} ... 2>&1`
  - `AccessLogger main.main main.setupFlagSet` (labkit access logger wired into `main`)
- Repo: no `GITLAB_WORKHORSE_LOG_FILE` override; `templates/config/workhorse/config.toml.j2` lines 13-15 put the published port on a TCP listener of the same process.
- Verdict: canary declared. The access record's `uri` field is labkit's standard field and could not be read as a string from the Go binary.

### web-app-hermes

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/nousresearch/hermes-agent:v2026.9.24` (mirror)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rnE "access_log|AppRunner\(|run_app\(|TCPSite\(" /opt/hermes/gateway`
  - `docker run --rm --entrypoint sed <image> -n 200,300p /opt/hermes/hermes_logging.py` (likewise `gateway/run.py` 5225-5265, `hermes_cli/gateway.py`, `hermes_cli/service_manager.py` 450-470)
- Output:
  - `api_server.py:4281: self._runner = web.AppRunner(self._app)`, aiohttp's access logger at INFO
  - `setup_logging` adds only rotating file handlers (`agent.log`, `errors.log`, `gateway.log`)
  - `gateway/run.py`: the stderr handler comes only with a verbosity, `0` meaning `WARNING`; the supervised child runs `hermes gateway run --replace` without `-v`
- Repo: `meta/services.yml` line 49 `webui.enabled: false`, so the published port is the gateway API (`API_SERVER_PORT`).
- Verdict: superseded, see the later checks below.

### web-app-jitsi

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/jitsi/web:stable-11031` (mirror)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rnE 'nginx' /etc/services.d /etc/cont-init.d /etc/s6-overlay`
  - `docker run --rm --entrypoint sed <image> -n '115,132p' /etc/cont-init.d/10-config`
  - `docker run --rm --entrypoint grep <image> -rnE 'access_log|error_log' /defaults /etc/nginx /etc/cont-init.d /etc/services.d`
  - `docker run --rm --entrypoint sed <image> -n '40,62p' /defaults/nginx.conf`
- Output:
  - `/etc/services.d/nginx/run:3: exec nginx -c /config/nginx/nginx.conf`
  - `tpl /defaults/nginx.conf > /config/nginx/nginx.conf` (rendered on every start)
  - `/defaults/nginx.conf:59: access_log /dev/stdout jitsi_log;`
  - `log_format jitsi_log ... '"$request_method $loggable_uri $server_protocol" ' '$status ...'`
- Repo: `templates/design/nginx.conf.j2` only adds `alias` locations.
- Verdict: canary declared.

### web-app-kix

- Image: `ghcr.io/infinito-nexus/core/mirror/docker-registry.kixdesk.com/public/proxy:stable` (mirror)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rnE "access_log|error_log|log_format" /etc/nginx`
  - `docker run --rm --entrypoint ls <image> -la /var/log/nginx`
- Output:
  - `/etc/nginx/nginx.conf:22: access_log /var/log/nginx/access.log main;`; the only `access_log off` sits in `health.conf` (`listen 1234`)
  - `access.log -> /dev/stdout`
- Repo: `templates/kix-proxy.default.conf.j2` (mounted as `conf.d/default.conf`) has no `access_log`, so it inherits stdout.
- Verdict: canary declared.

### web-app-lam

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/ldapaccountmanager/lam:9.7` (mirror; the role's image builds on it)
- Commands:
  - `docker run --rm --entrypoint sh <image> -c 'grep -nE "VirtualHost|Log" /etc/apache2/sites-available/lam.conf; grep -nv "^#" /etc/apache2/conf-available/other-vhosts-access-log.conf; sed -n 200,215p /etc/apache2/apache2.conf; grep -n Listen /etc/apache2/ports.conf'`
  - `docker run --rm --entrypoint ls <image> -la /var/log/apache2`
- Output:
  - `lam.conf`: `<VirtualHost *:80>` without its own `CustomLog`
  - `other-vhosts-access-log.conf:2: CustomLog ${APACHE_LOG_DIR}/other_vhosts_access.log vhost_combined` (enabled; the format carries `%r`)
  - `other_vhosts_access.log -> /dev/stdout`
- Repo: `meta/volumes.yml` mounts only PHP ini files.
- Verdict: canary declared.

### web-app-magento

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/markoshust/magento-nginx:1.30` (mirror)
- Commands:
  - `docker run --rm --entrypoint sh <image> -c 'grep -nE "access_log|error_log|log_format|include" /etc/nginx/nginx.conf; ls -la /etc/nginx/conf.d; grep -rnE "access_log|error_log" /etc/nginx/conf.d; ls -la /var/log/nginx'`
- Output:
  - `/etc/nginx/nginx.conf:24: access_log /var/log/nginx/access.log main;`, `:35: include /etc/nginx/conf.d/*.conf;`
  - no `access_log` in `conf.d`; `access.log -> /dev/stdout`
- Repo: `templates/nginx-default.conf.j2` (mounted as `conf.d/default.conf`) has no `access_log`. Its line 13 includes `/var/www/html/nginx[.]conf` from the Magento code volume, which is not in the image.
- Verdict: canary declared. The canary path falls through to `location /` and `index.php`; the included Magento file could not be read here, and the deploy's canary proves it.

### web-app-mailu

- Image: `ghcr.io/heviat/nginx:2024.06` (upstream; the mirror has no such tag)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rnE 'access_log|error_log|LOG_LEVEL|log_format' /conf /start.py`
  - `docker run --rm --entrypoint sed <image> -n 30,60p /conf/nginx.conf`
- Output:
  - `/conf/nginx.conf:50: access_log /dev/stdout combined if=$loggable;`
  - `map $request_uri $loggable` sets only `/health` and `/auth/email` to `0`, `default 1`
  - no `LOG_LEVEL` in `/conf` or `/start.py`
- Repo: `templates/env.j2` line 35 `LOG_DRIVER=syslog` is only an environment variable; the compose service logs to journald (`roles/sys-svc-container/templates/logging.yml.j2`).
- Verdict: canary declared.

### web-app-meta

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/infinito-nexus/meta:2.3.0` (mirror)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint ls <image> -la /var/log/nginx /etc/nginx/conf.d`
  - `docker run --rm --entrypoint grep <image> -rnE 'access_log|log_format' /etc/nginx/nginx.conf /etc/nginx/conf.d`
- Output:
  - Cmd `nginx -g daemon off;`
  - `/etc/nginx/nginx.conf:22: access_log /var/log/nginx/access.log main;` (format `main` carries `"$request"`), `access.log -> /dev/stdout`
  - `conf.d/default.conf` has no `access_log`
- Repo: `meta/volumes.yml` mounts only `/var/lib/mig`.
- Verdict: canary declared.

### web-app-openclaw

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/openclaw/openclaw:2026.7.1` (mirror)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rlE 'createServer\(' /app/dist`
  - `docker run --rm --entrypoint sed <image> -n 790,1060p /app/dist/server.impl-lJB82buu.js`
- Output:
  - `handleRequest` ends an unmatched path with `res.statusCode = 404; ... res.end("Not Found");` and logs nothing; `console.error` only for unhandled errors
- Repo: `templates/compose.yml.j2` line 17 runs `node dist/index.js gateway run`.
- Verdict: skipped. A 404 is never logged.

### web-app-openpost

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/getopenpost/openpost:v7.42.2` (mirror)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint sh <image> -c "grep -aoF 'An HTTP request failed' /app/openpost ..."`
  - the binary is stripped, so the decision comes from the source: `git clone --depth 1 --branch v7.42.2 https://github.com/getopenpost/openpost.git`
- Output:
  - Cmd `./openpost all`; the binary links `echo/v4/middleware.RequestLoggerWithConfig`
  - `apps/server/cmd/openpost/main.go:136`: `runtimeLogger := operationallogging.New(os.Stdout, ...)`
  - `main.go:260-282`: `e.Use(middleware.RequestLoggerWithConfig(...))` with `LogURIPath: true`, whose `LogValuesFunc` calls `runtimeLogger.Info("http_request", "method", ..., "path", values.URIPath, ..., "status", values.Status, ...)` for every request
  - `apps/server/internal/operational/logging/logging.go:26`: `slog.NewJSONHandler(output, &slog.HandlerOptions{ReplaceAttr: replaceAttribute})`, no `Level`, so `INFO` passes
- Verdict: canary declared. Each request writes a JSON `http_request` line with its path to stdout.

### web-app-openproject

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/openproject/openproject:18` (mirror)
- Commands:
  - `docker run --rm --entrypoint sh <image> -c 'cat /app/docker/prod/proxy; cat -n /app/docker/prod/Caddyfile.erb; ls -la /etc/caddy'`
- Output:
  - the proxy script runs `exec /usr/bin/caddy run --config /etc/caddy/Caddyfile`, rendered from `Caddyfile.erb`
  - `Caddyfile.erb` lines 7-66 have no `log` directive
- Repo: `meta/volumes.yml` mounts nothing over `/etc/caddy`.
- Verdict: skipped. Caddy writes no access log without `log`.

### web-app-opentalk

- Image: `ghcr.io/infinito-nexus/core/mirror/registry.opencode.de/opentalk/web-frontend:v2.9.2` (mirror)
- Commands:
  - `docker run --rm --entrypoint sh <image> -c 'ls -la /var/log/nginx; cat -n /etc/nginx/nginx.conf; sed -n 1,35p /etc/nginx/templates/default.conf.template'`
- Output:
  - `default.conf.template:14: access_log /dev/stdout main;` (format `main` carries `"$request"`), included through `nginx.conf`
  - `access.log -> /dev/stdout`
- Repo: no nginx mounts.
- Verdict: canary declared.

### web-app-penpot

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/penpotapp/frontend:2.19.5` (mirror)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint sh <image> -c 'grep -nE "access_log|log_format" /tmp/nginx.conf.template; sed -n 90,230p /tmp/nginx.conf.template | grep ...'`
- Output:
  - Entrypoint `/bin/bash /entrypoint.sh` (ends in `exec "$@"`); `entrypoint.sh` renders `/tmp/nginx.conf.template` to `/etc/nginx/nginx.conf`
  - template line 44: `access_log /dev/stdout penpot_upstream;` (format carries `"$request"`); `access_log off` only for `/readyz` and the 8082 status server
- Repo: `templates/compose.yml.j2` lines 8-11 only wait on DNS and run `exec nginx`, so the entrypoint still renders the config.
- Verdict: canary declared.

### web-app-phpldapadmin

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/phpldapadmin/phpldapadmin:2.3.11` (mirror)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint sh <image> -c 'cat -n /etc/caddy/Caddyfile; tail -15 /sbin/init-docker; ls /etc/caddy'`
- Output:
  - FrankenPHP with `--config /etc/caddy/Caddyfile`, `SERVER_NAME=:8080`
  - `Caddyfile:19-26`: the `log {` block is commented out (`#log {`); no other `log`
- Repo: no `CADDY_*` environment and no Caddyfile mount.
- Verdict: skipped.

### web-app-semaphore

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/semaphoreui/semaphore:v2.20.24` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config}}'`
  - `docker run --rm --entrypoint cat <image> /usr/local/bin/server-wrapper`
  - `docker run --rm --entrypoint /usr/local/bin/semaphore <image> server --help`
  - `docker run --rm --entrypoint grep <image> -aoE "gorilla/handlers\.[A-Za-z]+|LoggingHandler|log_http|access_log|AccessLog|request_log|RequestLogger|Logging[A-Za-z]*Handler" /usr/local/bin/semaphore`
- Output:
  - `"Cmd":["/usr/local/bin/server-wrapper"]`, which ends in `exec /usr/local/bin/semaphore server --config "${SEMAPHORE_CONFIG_PATH}/config.json"`
  - `server --help`: only `--log-level` and `--debug-filter`, no access-log option
  - the binary holds only `gorilla/handlers.init`, `.getIP`, `.getScheme`, `.ProxyHeaders`; no `LoggingHandler`
- Repo: `templates/env.j2` sets no log variables.
- Verdict: skipped. Semaphore has no request logger.

### web-app-shopware

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/shopware/docker-base:8.3.36-caddy` (mirror; the role's `web` image builds on it)
- Commands:
  - `docker run --rm --entrypoint cat <image> /etc/supervisord.conf /etc/caddy/Caddyfile`
- Output:
  - supervisord `[program:caddy]`: `command=/usr/sbin/caddy run --config /etc/caddy/Caddyfile`, `stdout_logfile=/dev/stderr`
  - Caddyfile line 1 `:8000`, line 3 `log` (Caddy's access log, to stderr by default)
- Repo: `files/Dockerfile` adds only PHP extensions and the app; nothing overrides the Caddyfile or supervisord.
- Verdict: canary declared.

### web-app-snipe-it

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/snipe/snipe-it:v8.8.6-alpine` (mirror; the role's image builds on it)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rnE "CustomLog|ErrorLog|LogFormat|access_log|httpd -D|exec " /etc/apache2/httpd.conf /etc/apache2/conf.d /startup.sh`
  - `docker run --rm --entrypoint ls <image> -la /var/log/apache2 /var/www/logs`
- Output:
  - `/etc/apache2/conf.d/default.conf:16: CustomLog ${APACHE_LOG_DIR}/access.log combined`
  - `/startup.sh:159: export APACHE_LOG_DIR=/var/log/apache2`, `/startup.sh:160: exec httpd -DNO_DETACH`
  - `/var/log/apache2` is a plain empty directory, `/var/www/logs -> /var/log/apache2`; nothing links to `/dev/stdout`
- Repo: `files/Dockerfile` only changes the migrate line and adds `infinito-sso.conf`.
- Verdict: superseded, see the later checks below.

### web-app-socialhome

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/social-home-io/socialhome:2026.12.1` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config}}'`
  - `docker run --rm --entrypoint sed <image> -n "3685,3712p" .../socialhome/app.py`
- Output:
  - `"Cmd":["python","-m","socialhome"]`; `__main__.py` runs aiohttp `web.run_app(..., access_log_class=RedactingAccessLogger)`
  - `app.py:3704: logging.getLogger("aiohttp.access").setLevel(logging.WARNING)`
- Repo: `socialhome.toml.j2` and `env.j2` carry no log settings.
- Verdict: skipped. aiohttp writes access lines at INFO, and the app raises that logger to WARNING.

### web-app-weblate

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/weblate/weblate:2026.12` (mirror)
- Commands:
  - `docker run --rm --entrypoint grep <image> -rnE "access_log|..." /app/bin/start /etc/nginx /etc/supervisor`
  - `docker run --rm --entrypoint ls <image> -la /var/log/nginx`
  - `docker run --rm --entrypoint sh <image> -c 'grep -rn EARLY_NGINX ...; sed -n 750,795p /app/bin/start'`
- Output:
  - `/etc/nginx/nginx.conf:46: access_log /var/log/nginx/access.log;`, and `access.log -> /dev/stdout`
  - `/etc/nginx/default.tpl` lines 3 and 159 `access_log off;` only inside `{% if EARLY_NGINX %}`, the startup page that `stop_early_nginx` stops
  - `/etc/supervisor/conf.d/web.conf` `[program:nginx]`: `stdout_logfile=/dev/fd/1`
- Repo: `env.j2` sets `WEBLATE_LOGLEVEL=INFO`; nothing overrides nginx or `/var/log`.
- Verdict: canary declared.

### web-app-zammad

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/zammad/zammad:7.1.2` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config.Entrypoint}} {{json .Config.Cmd}}'`
  - `docker run --rm --entrypoint ls <image> -la /docker-entrypoint.sh /opt/zammad/bin/docker-entrypoint`
  - `docker run --rm --entrypoint cat <image> /opt/zammad/bin/docker-entrypoint`
  - `docker run --rm --entrypoint grep <image> -nE 'access_log|error_log|server_name|listen' /opt/zammad/contrib/nginx/zammad.conf /etc/nginx/nginx.conf`
- Output:
  - `zammad-nginx` branch: `-e 's#/var/log/nginx/zammad.\(access\|error\).log#/dev/stdout#g' < contrib/nginx/zammad.conf > /etc/nginx/sites-enabled/default`, then `exec /usr/sbin/nginx -g 'daemon off;'`
  - `zammad.conf:29: access_log /var/log/nginx/zammad.access.log;` (rewritten to `/dev/stdout`), `/etc/nginx/nginx.conf:41: access_log /dev/stdout;`
- Repo: `templates/compose.yml.j2` lines 94-96 run the same entrypoint patched only for `resolv.conf`.
- Verdict: canary declared.

### web-svc-collabora

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/collabora/code:26.04.6.2.1` (mirror)
- Commands (the image has no `cat` or `grep`):
  - `docker image inspect <image> --format '{{json .Config}}'`
  - `docker create --name collabora-inspect-tmp <image>`, `docker cp collabora-inspect-tmp:/etc/coolwsd/coolwsd.xml <scratch>/coolwsd.xml`, `docker rm collabora-inspect-tmp` (likewise for `/usr/bin/coolwsd`); the containers never started. This ran before the read-only rule and would not be allowed under it.
  - on the host: `strings -n 3 -t x coolwsd.bin`, `objdump -d coolwsd.bin`
- Output:
  - Entrypoint `/usr/bin/coolwsd --use-env-vars ... --o:logging.color=false ...` with no level flag
  - `coolwsd.xml:170`: `<level ... default="warning">warning</level>`
  - the only reference to `Unknown resource: ` (0xe5d03a) sits in `ClientRequestDispatcher::handleMessage`, behind the `WRN` prefix (0x4ed3f6) and followed by `COOLProtocol::getAbbreviatedMessage` of the raw request (0x4ed465)
- Repo: `templates/env.j2` `extra_params` sets only ssl, service root and post allow.
- Verdict: canary declared. The unmatched path logs at `WRN`, which the `warning` level passes, with the abbreviated raw request line. That the abbreviated message keeps the path is read from the call order in the binary, not from source; the deploy's canary proves it.

### web-svc-libretranslate

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/libretranslate/libretranslate:v1.10.0` (mirror; the role's image builds on it)
- Commands:
  - `docker run --rm --entrypoint cat <image> /app/scripts/entrypoint.sh /app/scripts/gunicorn_conf.py`
- Output:
  - `entrypoint.sh:57: ./venv/bin/gunicorn -c scripts/gunicorn_conf.py --workers $LT_THREADS --max-requests 250 ... 'wsgi:app()'`, without `--access-logfile`
  - `gunicorn_conf.py` defines only `child_exit` and `on_starting`, no `accesslog`
- Repo: `files/Dockerfile` appends only the worker-exit hook to that config.
- Verdict: superseded, see the later checks below.

### web-svc-logout

- Image: `ghcr.io/infinito-nexus/core/mirror/ghcr.io/kevinveenbirkenbach/universal-logout:v1.6.0` (mirror)
- Commands:
  - `docker image inspect <image> --format '{{json .Config}}'`
  - `docker run --rm --entrypoint ls <image> -la /app`
  - `docker run --rm --entrypoint sed <image> -n "125,140p;155,178p" /app/app.py`
- Output:
  - `"Cmd":["/bin/sh","-c","exec gunicorn --bind 0.0.0.0:${LOGOUT_PORT} --worker-class gthread --threads 8 app:app"]`, without `--access-logfile`; no `gunicorn.conf.py` in `/app`
  - `app.py` `after_request` only sets headers; request logging is `logger.debug` only
- Repo: compose and env set only `LOGOUT_PORT` and `LOGOUT_DOMAINS`.
- Verdict: superseded, see the later checks below.

