ARG S1_BASE_IMAGE
ARG S1_BASE_VERSION
FROM ${S1_BASE_IMAGE}:${S1_BASE_VERSION}

ARG S1_USER
ARG S1_UID
ARG S1_GID
ARG S1_PORT
ARG S1_HEALTH_PATH
ARG S1_HF_HOME
ARG S1_FLAVOR
ARG S1_GPU
ARG S1_JEFF_REPOSITORY
ARG S1_JEFF_REF
ARG TORCH_VERSION

COPY package-frontend-ca.crt /opt/package-frontend-ca.crt
COPY package-frontend-ca.sh /usr/local/bin/package-frontend-ca.sh
RUN /usr/local/bin/package-frontend-ca.sh

ENV HF_HOME=${S1_HF_HOME}

RUN groupadd --system --gid "${S1_GID}" "${S1_USER}" \
 && useradd --system --uid "${S1_UID}" --gid "${S1_GID}" --create-home --shell /usr/sbin/nologin "${S1_USER}"

COPY build.sh entrypoint.sh /usr/local/bin/
COPY requirements.txt /opt/s1/requirements.txt

RUN bash /usr/local/bin/build.sh \
 && mkdir -p "${HF_HOME}" \
 && chown -R "${S1_UID}:${S1_GID}" "${HF_HOME}"

ENV S1_FLAVOR=${S1_FLAVOR}
ENV OTEL_PYTHON_LOGGER_PROVIDER=default_logger_provider
ENV S1_HEALTH_URL=http://127.0.0.1:${S1_PORT}/${S1_HEALTH_PATH}

USER ${S1_UID}:${S1_GID}

HEALTHCHECK --interval=2m --timeout=5s --retries=3 --start-period=10m --start-interval=5s \
  CMD ["python3", "-c", "import os, urllib.request; urllib.request.urlopen(os.environ['S1_HEALTH_URL'], timeout=5)"]

ENTRYPOINT ["bash", "/usr/local/bin/entrypoint.sh"]
