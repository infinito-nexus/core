ARG DASHBOARD_IMAGE
ARG DASHBOARD_VERSION
FROM ${DASHBOARD_IMAGE}:${DASHBOARD_VERSION} AS templates

RUN rm -rf /var/lib/apt/lists/* \
  && apt-get -o Acquire::Retries=3 update \
  && apt-get -o Acquire::Retries=3 install -y --no-install-recommends patch \
  && rm -rf /var/lib/apt/lists/*

COPY patch/inline-handlers.patch /tmp/inline-handlers.patch
RUN patch -d / -p1 -F0 -i /tmp/inline-handlers.patch

FROM ${DASHBOARD_IMAGE}:${DASHBOARD_VERSION}

COPY --from=templates /app/templates/ /app/templates/
COPY javascript/handlers.js /app/static/js/handlers.js
COPY i18n-content/ /app/i18n/content/
