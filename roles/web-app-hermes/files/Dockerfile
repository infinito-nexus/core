ARG HERMES_IMAGE
ARG HERMES_VERSION
FROM ${HERMES_IMAGE}:${HERMES_VERSION}

RUN rm -rf /var/lib/apt/lists/* \
    && apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends keepassxc-minimal \
    && rm -rf /var/lib/apt/lists/*
