ARG RUNNER_BASE_IMAGE
FROM ${RUNNER_BASE_IMAGE}

ARG RUNNER_USER
ARG RUNNER_UID
ARG RUNNER_GID

RUN rm -rf /var/lib/apt/lists/* \
    && apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        gnupg \
        jq \
        libicu-dev \
        libssl-dev \
        gettext-base \
        make \
        python3 \
        python3-pip \
        python3-venv \
        sudo \
        tar \
    && curl --connect-timeout 5 --max-time 60 -fsSL https://download.docker.com/linux/ubuntu/gpg \
        | gpg --dearmor -o /usr/share/keyrings/docker.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/docker.gpg] \
        https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        > /etc/apt/sources.list.d/docker.list \
    && apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends docker-buildx-plugin docker-ce-cli docker-compose-plugin \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf python3 /usr/bin/python

RUN groupadd -g "${RUNNER_GID}" "${RUNNER_USER}" \
    && useradd -u "${RUNNER_UID}" -g "${RUNNER_GID}" -m -s /bin/bash "${RUNNER_USER}" \
    && echo "${RUNNER_USER} ALL=(ALL) NOPASSWD: ALL" > "/etc/sudoers.d/${RUNNER_USER}" \
    && chmod 0440 "/etc/sudoers.d/${RUNNER_USER}"

COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

WORKDIR /runner
USER ${RUNNER_UID}:${RUNNER_GID}
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
