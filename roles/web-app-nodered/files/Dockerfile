ARG NODERED_BASE
FROM ${NODERED_BASE}

USER root
WORKDIR /opt/infinito
COPY javascript/package.json javascript/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund && \
    npm cache clean --force
COPY javascript/ ./
COPY sql/ ./sql/

ARG NODERED_USER
USER ${NODERED_USER}
WORKDIR /usr/src/node-red
