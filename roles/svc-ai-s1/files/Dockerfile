ARG S1_BASE_IMAGE
ARG S1_BASE_VERSION
FROM ${S1_BASE_IMAGE}:${S1_BASE_VERSION}

ARG S1_FLAVOR
ARG S1_GPU
ARG S1_JEFF_REPOSITORY
ARG S1_JEFF_REF
ARG TORCH_VERSION

COPY package-frontend-ca.crt /opt/package-frontend-ca.crt
COPY package-frontend-ca.sh /usr/local/bin/package-frontend-ca.sh
RUN /usr/local/bin/package-frontend-ca.sh

COPY build.sh entrypoint.sh /usr/local/bin/
COPY requirements.txt /opt/s1/requirements.txt

RUN bash /usr/local/bin/build.sh

ENV S1_FLAVOR=${S1_FLAVOR}
ENV OTEL_PYTHON_LOGGER_PROVIDER=default_logger_provider

ENTRYPOINT ["bash", "/usr/local/bin/entrypoint.sh"]
