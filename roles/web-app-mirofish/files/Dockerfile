ARG MIROFISH_NODE_BASE
ARG MIROFISH_PYTHON_BASE
ARG MIROFISH_NGINX_BASE

FROM ${MIROFISH_NODE_BASE} AS source

ARG MIROFISH_REPO_URL
ARG MIROFISH_REF

RUN rm -rf /var/lib/apt/lists/* && \
    apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    git ca-certificates && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN git init -q . && \
    git remote add origin "${MIROFISH_REPO_URL}" && \
    git fetch -q --depth=1 origin "${MIROFISH_REF}" && \
    git checkout -q --detach FETCH_HEAD && \
    test "$(git rev-parse HEAD)" = "${MIROFISH_REF}" && \
    rm -rf .git

FROM source AS frontend-build

ARG MIROFISH_API_BASE_URL

WORKDIR /app/frontend
RUN npm ci --no-fund --no-audit && \
    VITE_API_BASE_URL="${MIROFISH_API_BASE_URL}" npm run build

FROM ${MIROFISH_PYTHON_BASE} AS backend

ARG MIROFISH_UV_VERSION
ARG MIROFISH_GUNICORN_VERSION
ARG MIROFISH_BACKEND_DIR
ARG MIROFISH_BACKEND_USER
ARG MIROFISH_BACKEND_UID
ARG MIROFISH_BACKEND_GID

COPY --from=source /app /app

WORKDIR ${MIROFISH_BACKEND_DIR}
RUN pip install --no-cache-dir "uv==${MIROFISH_UV_VERSION}" && \
    uv sync --frozen --no-dev && \
    uv pip install --python .venv/bin/python "gunicorn==${MIROFISH_GUNICORN_VERSION}" && \
    groupadd --system --gid "${MIROFISH_BACKEND_GID}" "${MIROFISH_BACKEND_USER}" && \
    useradd --system --uid "${MIROFISH_BACKEND_UID}" --gid "${MIROFISH_BACKEND_GID}" --create-home --shell /usr/sbin/nologin "${MIROFISH_BACKEND_USER}" && \
    mkdir -p logs uploads && \
    chown -R "${MIROFISH_BACKEND_UID}:${MIROFISH_BACKEND_GID}" logs uploads

ENV PATH="${MIROFISH_BACKEND_DIR}/.venv/bin:${PATH}"
USER ${MIROFISH_BACKEND_UID}:${MIROFISH_BACKEND_GID}

FROM ${MIROFISH_NGINX_BASE} AS frontend

ARG MIROFISH_FRONTEND_DIST

COPY --from=frontend-build /app/frontend/dist ${MIROFISH_FRONTEND_DIST}
