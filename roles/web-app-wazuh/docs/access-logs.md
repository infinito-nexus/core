# Canary evidence: access-log options

Part of the [canary evidence](canary-evidence.md); the method and the image resolution are described there.

## Access-log options

### web-app-jenkins

- Image: `ghcr.io/infinito-nexus/core/mirror/docker.io/jenkins/jenkins:2.580.3-lts` (mirror; reachable on the retry)
- Commands: `docker run --rm --entrypoint sh <image> -c 'grep -n "JENKINS_OPTS\|jenkins_opts_array\|exec java" /usr/local/bin/jenkins.sh'`; winstone `8.1053.v85e6c1a_3b_278` source
- Output: `jenkins.sh:53` reads `JENKINS_OPTS`, `:55` `exec java … -jar "${JENKINS_WAR}" "${jenkins_opts_array[@]}"`; winstone `cmdline/Option.java:109-112` `accessLoggerClassName`, `simpleAccessLogger.format`, `simpleAccessLogger.file`; `accesslog/SimpleAccessLogger.java:98-99` logs `getHttpURI().getPath()`, the path without the query
- Repo: `templates/env.j2` sets `JENKINS_OPTS=--accessLoggerClassName=winstone.accesslog.SimpleAccessLogger --simpleAccessLogger.format=common --simpleAccessLogger.file=/dev/stdout`.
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
