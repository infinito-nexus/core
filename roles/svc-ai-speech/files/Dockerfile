ARG PIPER_BASE_IMAGE
ARG PIPER_BASE_VERSION
FROM ${PIPER_BASE_IMAGE}:${PIPER_BASE_VERSION}

COPY package-frontend-ca.crt /opt/package-frontend-ca.crt
COPY package-frontend-ca.sh /usr/local/bin/package-frontend-ca.sh
RUN /usr/local/bin/package-frontend-ca.sh

COPY requirements.txt /opt/piper/requirements.txt
RUN python3 -m venv --without-pip /opt/piper \
  && pip --python /opt/piper/bin/python install --no-cache-dir --root-user-action=ignore --require-hashes --only-binary=:all: --requirement /opt/piper/requirements.txt

ARG PIPER_USER
ARG PIPER_UID
ARG PIPER_GID
RUN groupadd --system --gid "${PIPER_GID}" "${PIPER_USER}" \
  && useradd --system --uid "${PIPER_UID}" --gid "${PIPER_GID}" --no-create-home --shell /usr/sbin/nologin "${PIPER_USER}"

COPY server.py /app/server.py

ENV ORT_DISABLE_TELEMETRY=1
USER ${PIPER_UID}:${PIPER_GID}
ENTRYPOINT ["python3", "/app/server.py", "--piper", "/opt/piper/bin/piper"]
