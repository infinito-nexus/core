ARG POLIS_NODE_SERVER_BASE
ARG POLIS_NODE_CLIENTS_BASE
ARG POLIS_RUST_BASE
ARG POLIS_PYTHON_BASE

FROM ${POLIS_NODE_CLIENTS_BASE} AS source

ARG POLIS_REPOSITORY
ARG POLIS_COMMIT
ARG POLIS_PATCH_FILES

RUN apk add --no-cache git

WORKDIR /src

RUN git init -q . \
 && git fetch -q --depth=1 "${POLIS_REPOSITORY}" "${POLIS_COMMIT}" \
 && git checkout -q --detach FETCH_HEAD

COPY patch/ ./infinito/patch/
COPY Dockerfile ./infinito/
RUN printf 'infinito/patch/%s\n' ${POLIS_PATCH_FILES} | xargs git apply \
 && git add -A \
 && git archive --format=tar.gz --prefix=polis/ --output=/source.tar.gz "$(git write-tree)" \
 && rm -rf .git

FROM ${POLIS_RUST_BASE} AS migrate

RUN apk add --no-cache musl-dev openssl-dev openssl-libs-static pkgconfig

COPY --from=source /src /src
WORKDIR /src/queue-rs
RUN cargo build --release --locked -p polis-migrate

FROM ${POLIS_NODE_SERVER_BASE} AS server-build

ARG POLIS_COMMIT

RUN apk add --no-cache python3

COPY --from=source /src/VERSION /src/VERSION_STABLE_COMMIT /
COPY --from=source /src/scripts/build_identity.py /src/scripts/build-identity.cjs /scripts/
COPY --from=source /src/server /app
WORKDIR /app
RUN npm ci --ignore-scripts --include=dev \
 && GIT_HASH="${POLIS_COMMIT}" npm run build \
 && npm prune --omit=dev --ignore-scripts

FROM ${POLIS_NODE_SERVER_BASE} AS polis

ARG POLIS_NODE_UID
ARG POLIS_NODE_GID

ENV NODE_ENV=production \
    POLIS_MIGRATIONS_DIR=/app/postgres/migrations

WORKDIR /app
COPY --from=migrate /src/queue-rs/target/release/polis-migrate /usr/local/bin/polis-migrate
COPY --from=server-build /app/package.json ./
COPY --from=server-build /app/node_modules ./node_modules
COPY --from=server-build /app/postgres/migrations ./postgres/migrations
COPY --from=server-build /app/dist ./dist

USER ${POLIS_NODE_UID}:${POLIS_NODE_GID}
CMD ["sh", "-c", "polis-migrate apply && exec node dist/index.js"]

FROM ${POLIS_NODE_CLIENTS_BASE} AS clients

ARG POLIS_COMMIT
ARG POLIS_HOSTNAME
ARG AUTH_AUDIENCE
ARG AUTH_CLIENT_ID
ARG AUTH_ISSUER

ENV NODE_ENV=production \
    GIT_HASH=${POLIS_COMMIT} \
    EMBED_SERVICE_HOSTNAME=${POLIS_HOSTNAME} \
    AUTH_AUDIENCE=${AUTH_AUDIENCE} \
    AUTH_CLIENT_ID=${AUTH_CLIENT_ID} \
    AUTH_ISSUER=${AUTH_ISSUER}

RUN apk add --no-cache git python3

COPY --from=source /src/VERSION /src/VERSION_STABLE_COMMIT /
COPY --from=source /src/scripts/build_identity.py /src/scripts/build-identity.cjs /src/scripts/client-error-prelude.cjs /scripts/
WORKDIR /app

FROM clients AS client-admin

COPY --from=source /src/client-admin ./
RUN npm ci --ignore-scripts --include=dev \
 && npm run build:prod

FROM clients AS client-participation

COPY --from=source /src/client-participation ./
RUN npm ci --ignore-scripts --include=dev \
 && npm run build:prod

FROM clients AS client-report

COPY --from=source /src/client-report ./
RUN npm ci --ignore-scripts --include=dev \
 && npm run build:prod

FROM ${POLIS_NODE_CLIENTS_BASE} AS file-server

ARG POLIS_NODE_UID
ARG POLIS_NODE_GID

ENV NODE_ENV=production

WORKDIR /app
COPY --from=source /src/file-server/package.json /src/file-server/package-lock.json /src/file-server/app.js ./
RUN npm ci --ignore-scripts
COPY --from=client-admin /app/build/ ./build/
COPY --from=client-participation /app/dist/ ./build/
COPY --from=client-report /app/dist/ ./build/
COPY --from=source /source.tar.gz ./build/

USER ${POLIS_NODE_UID}:${POLIS_NODE_GID}
CMD ["node", "app.js"]

FROM ${POLIS_PYTHON_BASE} AS math

ARG POLIS_MATH_UID
ARG POLIS_MATH_GID

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY --from=source /src/delphi/requirements.lock ./
RUN sed -i 's/\[[^]]*\]//' requirements.lock \
 && pip install --no-cache-dir --constraint requirements.lock \
      boto3 \
      click \
      numpy \
      pandas \
      psycopg2-binary \
      pyyaml \
      scikit-learn \
      scipy \
      sqlalchemy \
      threadpoolctl
COPY --from=source /src/delphi/polismath ./polismath
COPY --from=source /src/delphi/scripts/math_poller.py ./scripts/

USER ${POLIS_MATH_UID}:${POLIS_MATH_GID}
CMD ["python", "scripts/math_poller.py"]
