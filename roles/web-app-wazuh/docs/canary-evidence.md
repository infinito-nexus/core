# Canary evidence

Every check behind the verdicts in the [Canary coverage](../README.md#canary-coverage) section that rests on an image or an upstream source, not on this repository's own files.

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
- Repo: `templates/env.j2` sets no `LAYA_LOG_LEVEL`; laya is pinned to the verified `0.6.0` in [requirements/laya.txt](../../svc-ai-s1/files/requirements/laya.txt).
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
- Verdict: superseded, see [Files the agent reads](log-files.md#web-app-pretix).

### web-app-roulette-wheel

- Source: `git clone --depth 1 --branch master https://github.com/kevinveenbirkenbach/roulette-wheel.git` (the pinned `ref: master`)
- Output: `package.json` line 3 `"start": "webpack-dev-server --host 0.0.0.0 --allowed-hosts all"`; `webpack.config.js` lines 24-28 `devServer` only serves static files
- Verdict: superseded, see [Skipped with an option](access-logs.md#skipped-with-an-option).

## Further checks

- [Image checks](image-checks.md)
- [Files the agent reads](log-files.md)
- [Access-log options](access-logs.md)
