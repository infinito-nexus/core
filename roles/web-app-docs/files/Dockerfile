ARG DOCS_IMAGE
ARG DOCS_VERSION
ARG MERMAID_BUILDER_IMAGE
ARG MERMAID_BUILDER_VERSION

FROM ${MERMAID_BUILDER_IMAGE}:${MERMAID_BUILDER_VERSION} AS mermaid

ARG MERMAID_VERSION
ARG MERMAID_SHA256

WORKDIR /mermaid
RUN set -eu; \
    npm pack --silent --no-audit --no-fund "mermaid@${MERMAID_VERSION}"; \
    printf '%s  %s\n' "${MERMAID_SHA256}" "mermaid-${MERMAID_VERSION}.tgz" > mermaid.sha256; \
    sha256sum -c mermaid.sha256; \
    tar -xzf "mermaid-${MERMAID_VERSION}.tgz" package/dist/mermaid.min.js

FROM ${DOCS_IMAGE}:${DOCS_VERSION}

ARG DOCS_SOURCE_REPO

RUN rm -rf /var/lib/apt/lists/* \
  && apt-get -o Acquire::Retries=3 update \
  && apt-get -o Acquire::Retries=3 install -y --no-install-recommends git pandoc \
  && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
  myst-parser \
  pathspec \
  pyyaml \
  sphinx \
  sphinxawesome-theme \
  "infinito-nexus[deploy] @ git+${DOCS_SOURCE_REPO}"

COPY ./sphinx/python/ /app/
COPY ./sphinx/javascript/ /app/infinito_docs/assets/js/

COPY --from=mermaid --chmod=0644 /mermaid/package/dist/mermaid.min.js /app/infinito_docs/assets/js/mermaid.min.js
ADD ./sphinx/snapshot.tar.zst /snapshot/
RUN test ! -e /snapshot/snapshot.tar.zst

ENV PYTHONPATH=/app
WORKDIR /app

EXPOSE 8000

CMD ["python", "-m", "infinito_docs.server"]
