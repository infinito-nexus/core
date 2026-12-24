ARG TRANSLATE_BASE_IMAGE
ARG TRANSLATE_BASE_VERSION
FROM ${TRANSLATE_BASE_IMAGE}:${TRANSLATE_BASE_VERSION}

ARG TRANSLATE_PORT

COPY package-frontend-ca.crt /opt/package-frontend-ca.crt
COPY package-frontend-ca.sh /usr/local/bin/package-frontend-ca.sh
RUN /usr/local/bin/package-frontend-ca.sh

WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY python/translate_gateway /app/translate_gateway
COPY python/infinito_decider /app/infinito_decider

ARG TRANSLATE_USER
ARG TRANSLATE_UID
ARG TRANSLATE_GID
RUN groupadd --system --gid "${TRANSLATE_GID}" "${TRANSLATE_USER}" \
 && useradd --system --uid "${TRANSLATE_UID}" --gid "${TRANSLATE_GID}" --no-create-home --shell /usr/sbin/nologin "${TRANSLATE_USER}"
USER ${TRANSLATE_UID}:${TRANSLATE_GID}

ENV TRANSLATE_HOST=0.0.0.0
EXPOSE ${TRANSLATE_PORT}
CMD ["sh", "-c", "exec uvicorn translate_gateway.asgi:app --host \"${TRANSLATE_HOST}\" --port \"${TRANSLATE_PORT}\""]
