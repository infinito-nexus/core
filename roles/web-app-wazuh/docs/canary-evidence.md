# Canary evidence

Every check behind the verdicts in the [Canary coverage](../README.md) section that rests on an image or an upstream source, not on this repository's own files.

The question for each role is whether the container that owns `services.<entity>.ports.local.http` writes a line carrying the request path to stdout or stderr for `GET /INFINITO_WAZUH_CANARY-<entity>-<run>`, sent with the app's domain as `Host` (see Per-app canary in the README). A role's own templates, mounts and environment win over the image default.

Images resolve as `scripts/meta/resolve/image/service_ref.sh <role> <service> mirror` does: the GHCR mirror `ghcr.io/<owner>/<repository>/<INFINITO_GHCR_MIRROR_PREFIX>/<registry>/<name>:<version>` when it holds the tag, the upstream registry otherwise. CI sets `INFINITO_GHCR_MIRROR=true` ([call-test-workspace.yml](../../../.github/workflows/call-test-workspace.yml)); the prefix `mirror` comes from [default.env](../../../default.env), and the empty `INFINITO_GHCR_MIRROR_REPOSITORY` derives `infinito-nexus/core`. Where the role builds a thin layer on an upstream image, the check reads that base image; where it builds from source, it reads the source at the pinned ref.

The checks ran read-only: `docker image inspect`, or `docker run --rm --entrypoint <cat|grep|sed|ls|sh -c>` against the image, without host mounts and without starting the app. Exceptions are named at the app.

## Built from source

### svc-ai-s1

- Source: the PyPI package `laya[serve]`, unpinned in [build.sh](../../svc-ai-s1/files/shell/build.sh) line 35 (resolves to 0.6.0); started by `exec laya-serve` ([entrypoint.sh](../../svc-ai-s1/files/shell/entrypoint.sh) line 7).
- Commands:
  - `pip download --no-deps laya==0.6.0` (first attempt: `Tunnel connection failed: 502 Bad Gateway` from the development host's proxy; the retry downloaded `laya-0.6.0-py3-none-any.whl`)
  - `unzip -p laya-0.6.0-py3-none-any.whl laya-0.6.0.dist-info/entry_points.txt`, `unzip -p laya-0.6.0-py3-none-any.whl laya/serve.py`
- Output:
  - `laya-serve = laya.serve:main`
  - `serve.py:1901-1906`: `uvicorn.run(create_app(), host=host, port=_resolve_port(), log_level=_resolve_log_level(), http=NoDelayHTTPProtocol)`, without `access_log=False`; `serve.py:49` and `:941`: `LAYA_LOG_LEVEL` unset means uvicorn's default `info`
- Repo: `templates/env.j2` sets no `LAYA_LOG_LEVEL`; laya is pinned to the verified `0.6.0` in [requirements-laya.txt](../../svc-ai-s1/files/requirements-laya.txt).
- Verdict: canary declared. uvicorn's access log writes `"GET /INFINITO_WAZUH_CANARY-… HTTP/1.1" 404` to stdout.

### web-app-bookwyrm

- Source: `git clone --depth 1 --branch v0.10.2 https://github.com/bookwyrm-social/bookwyrm.git`
- Output:
  - `gunicorn.conf.py` sets `bind`, `workers`, `threads`, `max_requests`, `worker_class`, no `accesslog`
  - `bookwyrm/settings.py` lines 179-228: the `django` logger at `LOG_LEVEL` (`INFO`, line 171) on a console `logging.StreamHandler`
- Repo: [compose.yml.j2](../../web-app-bookwyrm/templates/compose.yml.j2) line 10 runs `gunicorn bookwyrm.wsgi:application` from `/app`, the clone.
- Verdict: canary declared. `django.request` writes `Not Found: /INFINITO_WAZUH_CANARY-…` to stderr.

### web-app-navigator

- Source: `git clone --depth 1 https://github.com/kevinveenbirkenbach/infinito-presentation.git` (default branch `master`, which pkgmgr installs; [tasks/main.yml](../../web-app-navigator/tasks/main.yml) lines 2-10)
- Output: `Dockerfile` line 25 `CMD ["python", "app.py"]`; `app.py` line 111 `app.run(host=host, port=port, debug=debug)`
- Verdict: canary declared. The werkzeug server logs each request to stderr.

### web-app-postmarks

- Source: `git clone --depth 1 --branch main https://github.com/ckolderup/postmarks.git` (the pinned `ref: main`)
- Output: `server.js` line 117 `app.use(simpleLogger);`; `src/util.js` line 138 `console.log(log)` with `${method}:${url} ${status}`
- Repo: [Dockerfile](../../web-app-postmarks/files/Dockerfile) line 39 `CMD ["node", "server.js"]`; the SSO patch adds only `proxyHeaderSso`, and no `ENVIRONMENT=production` redirect applies.
- Verdict: canary declared.

### web-app-pretix

- Source: `git clone --depth 1 --branch v2026.10.0 https://github.com/pretix/pretix.git`
- Output:
  - `deployment/docker/nginx.conf:29: access_log /var/log/nginx/access.log private;`, a file of Debian's nginx package
  - `deployment/docker/pretix.bash` lines 35-41: `gunicorn pretix.wsgi ... --log-level=info --bind=unix:/tmp/pretix.sock`, without `--access-logfile`
  - `src/pretix/settings.py` line 693: `django.request` drops 404s through `skip_not_found`
- Repo: [Dockerfile](../../web-app-pretix/files/Dockerfile) line 49 copies that `nginx.conf` unchanged.
- Verdict: superseded, see the later checks below.

### web-app-roulette-wheel

- Source: `git clone --depth 1 --branch master https://github.com/kevinveenbirkenbach/roulette-wheel.git` (the pinned `ref: master`)
- Output: `package.json` line 3 `"start": "webpack-dev-server --host 0.0.0.0 --allowed-hosts all"`; `webpack.config.js` lines 24-28 `devServer` only serves static files
- Verdict: superseded, see the later checks below.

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
- Repo: `templates/env.j2` line 4 sets `RAILS_LOG_TO_STDOUT=true`, as the role's first commit `73e74d0caf` did. `1055b41d1a` had changed it to `{{ MODE_DEBUG | lower }}`, which renders the non-empty `false` and so had the same effect through `.present?`. `templates/compose.yml.j2` line 16 runs puma.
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
- Repo: `templates/env.j2` line 35 `LOG_DRIVER=syslog` is only an environment variable; the compose service logs to journald (`plugins/lookup/container_logging.py` line 33).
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
  - `default.conf.template:14: access_log /dev/stdout main;` (format `main` carries `"$request"`), included through `nginx.conf:15`
  - `access.log -> /dev/stdout`
- Repo: no nginx mounts.
- Verdict: canary declared.

### web-app-penpot

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/penpotapp/frontend:2.19.5` (mirror)
- Commands:
  - `docker image inspect <image>`
  - `docker run --rm --entrypoint sh <image> -c 'grep -nE "access_log|log_format" /tmp/nginx.conf.template; sed -n 90,230p /tmp/nginx.conf.template | grep ...'`
- Output:
  - Entrypoint `/bin/bash /entrypoint.sh` (ends in `exec "$@"`); `entrypoint.sh:98-99` renders `/tmp/nginx.conf.template` to `/etc/nginx/nginx.conf`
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
  - `app.py:127` `after_request` only sets headers; request logging is `logger.debug` only
- Repo: compose and env set only `LOGOUT_PORT` and `LOGOUT_DOMAINS`.
- Verdict: superseded, see the later checks below.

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
- Collected: `confluence_access.*.log` on the new `confluence_logs` (`/opt/atlassian/confluence/logs`, empty in the image); `access_log.*` on the new `jira_logs` (`/opt/atlassian/jira/logs`, empty in the image). Canary: yes. Rotation: Tomcat; `ATL_TOMCAT_ACCESS_LOGS_MAXDAYS` from `services.<entity>.access_log_days` (14) replaces the image's `-1` (keep forever).

### web-app-xwiki

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/xwiki:18.10.0-postgres-tomcat` (mirror; the first pull timed out, the retry worked)
- Commands: `docker run --rm --entrypoint sh <image> -c 'grep -n -A4 AccessLogValve /usr/local/tomcat/conf/server.xml; ls -la /usr/local/tomcat/logs'`; the role's substitution printed without writing: `docker run --rm --entrypoint sh <image> -c 'sed "s#…suffix=\".txt\"#…suffix=\".txt\" maxDays=\"14\"#" /usr/local/tomcat/conf/server.xml | grep -n -A2 AccessLogValve'`
- Output: `prefix="localhost_access_log" suffix=".txt"`, `pattern="%h %l %u %t &quot;%r&quot; %s %b"`, no `maxDays`; `logs` is empty; after the substitution `suffix=".txt" maxDays="14"`
- Collected: `localhost_access_log.*.txt` on the new `xwiki_logs` (`/usr/local/tomcat/logs`). Canary: yes. Rotation: Tomcat, with `maxDays` from `services.xwiki.access_log_days` added by the role's Dockerfile, which fails the build when the substitution does not land.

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

## Access-log options

### web-app-jenkins

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/jenkins/jenkins:2.580.3-lts` (mirror; reachable on the retry)
- Commands: `docker run --rm --entrypoint sh <image> -c 'grep -n "JENKINS_OPTS\|jenkins_opts_array\|exec java" /usr/local/bin/jenkins.sh'`; winstone `8.1053.v85e6c1a_3b_278` source
- Output: `jenkins.sh:53` reads `JENKINS_OPTS`, `:55` `exec java … -jar "${JENKINS_WAR}" "${jenkins_opts_array[@]}"`; winstone `cmdline/Option.java:109-112` `accessLoggerClassName`, `simpleAccessLogger.format`, `simpleAccessLogger.file`; `accesslog/SimpleAccessLogger.java:98-99` logs `getHttpURI().getPath()`, the path without the query
- Repo: `templates/env.j2` sets `JENKINS_OPTS=--accessLoggerClassName=winstone.accesslog.SimpleAccessLogger --simpleAccessLogger.format=combined --simpleAccessLogger.file=/dev/stdout`.
- Verdict: canary declared.

### web-svc-libretranslate, svc-ai-libretranslate-engine, web-svc-logout, web-app-bridgy-fed

- Images: `…/libretranslate/libretranslate:v1.10.0` (gunicorn 23.0.0), `…/kevinveenbirkenbach/universal-logout:v1.6.0` (gunicorn 27.0.1); Bridgy Fed's pinned `requirements.pinned.txt:46` `gunicorn==26.2.0`
- Commands: `docker run --rm --entrypoint sh <image> -c '… grep -n "PATH_INFO\|RAW_URI" …/gunicorn/glogging.py'`
- Output: gunicorn `config.py` reads `GUNICORN_CMD_ARGS` (23.0.0 `:80-81`, 27.0.1 `:110-111`, 26.2.0 `:87-88`); `glogging.py` `'U': environ.get('PATH_INFO')` (23.0.0 `:306`, 27.0.1 `:318`) next to `RAW_URI` for `%(r)s`; the LibreTranslate entrypoint's `LT_POWERCYCLE` run exits (`app.py:1402-1404`) before gunicorn serves (`entrypoint.sh:57`)
- Repo: `GUNICORN_CMD_ARGS` from `GUNICORN_ACCESS_LOG_ARGS` (`group_vars/all/04_webserver.yml`): `--access-logfile - --access-logformat '%(h)s %(t)s "%(m)s %(U)s" %(s)s %(b)s'`, path only, so `id_token_hint` and OAuth `code=` never reach the log.
- Verdict: canary declared for all four.

### web-app-keycloak

- Image: `ghcr.io/infinito-nexus/core/mirror/quay.io/keycloak/keycloak:26.8.2` (mirror)
- Commands: `docker run --rm --entrypoint sh <image> -c '/opt/keycloak/bin/kc.sh start --help-all'`; `grep -a -o` on `/opt/keycloak/lib/lib/main/io.quarkus.quarkus-vertx-http-3.40.1.1.jar`; quarkus `3.40.1` source
- Output: `--http-access-log-enabled … Default: false`, `--http-access-log-pattern … Default: common`; the jar holds `RequestPathAttribute.class`; `RequestPathAttribute.java:9,24` `%R` returns `exchange.request().path()` (no query), while `%U` and `%r` return `uri()` (with query)
- Repo: `KC_HTTP_ACCESS_LOG_ENABLED=true`, `KC_HTTP_ACCESS_LOG_PATTERN=%h %t "%m %R %H" %s %b`.
- Verdict: canary declared; authorization codes, `id_token_hint` and `session_code` stay out of the log.

### web-app-mobilizon

- Image: `kaihuri/mobilizon:5.3.0` with `/lib/plug-1.20.4`, `/lib/phoenix-1.8.17`
- Commands: `beam_lib:chunks` on `Elixir.Mobilizon.Web.Endpoint.beam` (imports), `beam_disasm`; plug `v1.20.4` source
- Output: the Endpoint imports `Elixir.Plug.Logger` and calls it with `{atom,info}`; `plug` `logger.ex:31-33` logs `[conn.method, ?\s, conn.request_path]` (no query), `:39,55` `Sent <status> in <time>`; Phoenix's parameter dump is debug level (`router.ex:850-851`)
- Repo: `MOBILIZON_LOGLEVEL` is `info` outside debug (was `error`).
- Verdict: canary declared.

### Skipped with an option

- web-app-pihole: `FTLCONF_debug_webserver=true` logs only paths to the tailed `FTL.log` (`lua_web.c:61,77,120`), but the same switch turns on civetweb's `DEBUG_TRACE` (`civetweb.c:248`, about 130 sites including the Host header and the remote IP) into `/var/log/pihole/webserver.log`, which nothing rotates.
- web-svc-simpleicons: `DEBUG=router` prints `req.url` with its query (`router` 2.3.0 `index.js:155`), and `express` is unpinned (`"*"`, no lockfile).
- web-app-homeassistant: aiohttp's format is fixed in code (`web_log.py:61`, `%r` with the query); the logger component can only drop records (`logger/__init__.py:112`), not trim them.
- web-app-jellyfin: the ASP.NET request line carries `{Path}{QueryString}` (`HostingRequestStartingLog.cs:12`); a path-only line needs a Serilog `ExpressionTemplate` in `logging.json`, which ships (`jellyfin.deps.json:27`) but whose binding through configuration is not verified.
- web-app-chess: only `DEBUG=koa-router` (`@koa/router` 15.6.0 `index.js:991,1472`), path-only but about 14 debug lines per request.
- web-app-phpldapadmin: `CADDY_SERVER_EXTRA_DIRECTIVES=log` (`Caddyfile:46`) logs the URI with its query.
- web-svc-xmpp, web-app-mattermost, web-svc-seaweedfs, web-app-openproject, web-app-roulette-wheel: global debug logging, multi-line parameter dumps or changed behaviour, see the coverage table.
