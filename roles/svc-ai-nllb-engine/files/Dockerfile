ARG NLLB_BASE_IMAGE
ARG NLLB_BASE_VERSION
FROM ${NLLB_BASE_IMAGE}:${NLLB_BASE_VERSION}

ARG NLLB_GPU
ARG NLLB_MODELS_DIR
ARG TORCH_VERSION
ARG TRANSFORMERS_VERSION
ARG SENTENCEPIECE_VERSION
ARG FASTAPI_VERSION
ARG UVICORN_VERSION
ARG NLLB_USER
ARG NLLB_UID
ARG NLLB_GID

COPY package-frontend-ca.crt /opt/package-frontend-ca.crt
COPY package-frontend-ca.sh /usr/local/bin/package-frontend-ca.sh
RUN /usr/local/bin/package-frontend-ca.sh

COPY build.sh /usr/local/bin/build.sh
RUN bash /usr/local/bin/build.sh

RUN groupadd --system --gid "${NLLB_GID}" "${NLLB_USER}" \
  && useradd --system --uid "${NLLB_UID}" --gid "${NLLB_GID}" --no-create-home --shell /usr/sbin/nologin "${NLLB_USER}" \
  && mkdir -p "${NLLB_MODELS_DIR}" \
  && chown "${NLLB_UID}:${NLLB_GID}" "${NLLB_MODELS_DIR}"

WORKDIR /app
COPY server.py /app/server.py

USER ${NLLB_UID}:${NLLB_GID}
CMD ["sh", "-c", "exec uvicorn server:app --app-dir /app --host \"${NLLB_HOST}\" --port \"${NLLB_PORT}\""]
