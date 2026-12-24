# Multi-stage Hugo build:
#   Stage 1 (builder) runs Hugo against the cloned upstream content.
#   Stage 2 (serve)   ships the rendered /public/ via nginx.
# Both base-image refs are pinned via build args sourced from
# meta/services.yml and surface in the global image-drift report.

ARG HUGO_BUILDER_IMAGE
ARG HUGO_BUILDER_VERSION
ARG HUGO_NGINX_IMAGE
ARG HUGO_NGINX_VERSION

FROM ${HUGO_BUILDER_IMAGE}:${HUGO_BUILDER_VERSION} AS builder

ARG HUGO_BASE_URL
ARG HUGO_ENVIRONMENT
ARG HUGO_MINIFY
ARG HUGO_DOCS_SOURCE
ENV HUGO_SERVICES_GOOGLEANALYTICS_ID=""

USER root
RUN install -d -o hugo -g hugo /src /public
USER hugo:hugo

WORKDIR /src
COPY --chown=hugo:hugo ./services/repository/ /src/

RUN set -eu; \
    if [ -f package.json ]; then \
        npm install --no-audit --no-fund --no-progress; \
    fi

COPY --chown=hugo:hugo ./services/news/releases.json /src/assets/news/releases.json

RUN set -eu; \
    adapter=content/en/news/_content.gotmpl; \
    if [ "${HUGO_DOCS_SOURCE}" = "true" ] && [ -f "$adapter" ]; then \
        grep -qF 'partial "helpers/funcs/get-remote-data.html"' "$adapter"; \
        sed -i 's#partial "helpers/funcs/get-remote-data.html" [^ ]* }}#resources.Get "news/releases.json" | transform.Unmarshal }}#' "$adapter"; \
        if grep -qF 'get-remote-data' "$adapter"; then exit 1; fi; \
    fi

COPY --chown=hugo:hugo ./services/github/ /src/assets/github/

RUN set -eu; \
    info=layouts/_partials/helpers/funcs/get-github-info.html; \
    if [ "${HUGO_DOCS_SOURCE}" = "true" ]; then \
        grep -qF 'resources.GetRemote' "$info"; \
        sed -i 's#resources.GetRemote [^)]*#resources.Get "github/hugo.json"#' "$info"; \
        if grep -qF 'GetRemote' "$info"; then exit 1; fi; \
    fi

COPY --chown=hugo:hugo ./services/design/ /design/

RUN set -eu; \
    if [ -f /design/apply.sh ]; then \
        sh /design/apply.sh /src; \
    fi

RUN set -eu; \
    if [ -f /design/env ]; then \
        . /design/env; \
    fi; \
    if [ "${HUGO_MINIFY}" = "true" ]; then \
        hugo --minify -e "${HUGO_ENVIRONMENT}" -b "${HUGO_BASE_URL}" -d /public; \
    else \
        hugo -e "${HUGO_ENVIRONMENT}" -b "${HUGO_BASE_URL}" -d /public; \
    fi

FROM ${HUGO_NGINX_IMAGE}:${HUGO_NGINX_VERSION}

COPY --from=builder /public/ /usr/share/nginx/html/

EXPOSE 80
