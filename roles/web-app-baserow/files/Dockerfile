ARG BASEROW_IMAGE
ARG BASEROW_VERSION
FROM ${BASEROW_IMAGE}:${BASEROW_VERSION} AS shared

COPY infinito_sso.py /baserow/backend/src/baserow/infinito_sso.py
COPY infinito_sso_subject/ /baserow/backend/src/baserow/infinito_sso_subject/
COPY settings_patch.py /tmp/infinito_baserow_settings_patch.py
RUN cat /tmp/infinito_baserow_settings_patch.py >> /baserow/backend/src/baserow/config/urls.py

FROM shared AS rootless

RUN install -m 0755 /usr/bin/caddy /usr/bin/caddy.plain \
  && mv /usr/bin/caddy.plain /usr/bin/caddy

FROM shared
