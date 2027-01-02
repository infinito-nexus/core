ARG NODE_BASE
FROM ${NODE_BASE} AS build

ARG ATMO_REPO_URL
ARG ATMO_REF
ARG ATMO_SIGNUP_PDS
ARG ATMO_TLD

RUN rm -rf /var/lib/apt/lists/* && \
    apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    git ca-certificates && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN git init -q . && \
    git remote add origin "${ATMO_REPO_URL}" && \
    git fetch -q --depth=1 origin "${ATMO_REF}" && \
    git checkout -q --detach FETCH_HEAD && \
    rm -rf .git

RUN npm install -g --no-fund --no-audit "$(node -p "require('./package.json').packageManager")" && \
    pnpm install --frozen-lockfile

RUN settings=apps/web/src/lib/atproto/settings.ts && \
    grep -qx "export const ALLOW_SIGNUP = true;" "${settings}" && \
    grep -q "production: 'https://selfhosted.social/'" "${settings}" && \
    if [ -n "${ATMO_SIGNUP_PDS}" ]; then \
      sed -i "s|production: 'https://selfhosted.social/'|production: '${ATMO_SIGNUP_PDS}'|" "${settings}"; \
    else \
      sed -i "s|^export const ALLOW_SIGNUP = true;$|export const ALLOW_SIGNUP = false;|" "${settings}"; \
    fi

RUN hosts=apps/web/node_modules/@atcute/oauth-node-client/../oauth-types/dist/schemas/utils.js && \
    grep -qF "return tld === 'test' || tld === 'local' || tld === 'localhost' || tld === 'invalid' || tld === 'example';" "${hosts}" && \
    sed -i "s/tld === '${ATMO_TLD}'/false/" "${hosts}"

RUN footer=apps/web/src/lib/components/AppFooter.svelte && \
    grep -qx "<LegalFooter" "${footer}" && \
    sed -i "s|^<LegalFooter$|<LegalFooter data-sveltekit-reload|" "${footer}"

RUN pnpm --filter web build

FROM ${NODE_BASE}

RUN rm -rf /var/lib/apt/lists/* && \
    apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    ca-certificates python3 && \
    rm -rf /var/lib/apt/lists/*

COPY --from=build /app /app
COPY cron.py /opt/atmo/

ARG ATMO_DATA_DIR
ARG ATMO_UID
ARG ATMO_GID
RUN mkdir -p "${ATMO_DATA_DIR}" && \
    chown -R "${ATMO_UID}:${ATMO_GID}" /app/apps/web "${ATMO_DATA_DIR}"

ENV WRANGLER_SEND_METRICS=false
USER ${ATMO_UID}:${ATMO_GID}
WORKDIR /app/apps/web
