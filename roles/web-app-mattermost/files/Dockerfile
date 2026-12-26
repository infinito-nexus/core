ARG MATTERMOST_BASE_IMAGE
ARG MATTERMOST_BASE_VERSION

FROM ${MATTERMOST_BASE_IMAGE}:${MATTERMOST_BASE_VERSION}

ARG MATTERMOST_VERSION
ARG MATTERMOST_USER
ARG MATTERMOST_UID
ARG MATTERMOST_GID

RUN rm -rf /var/lib/apt/lists/* \
  && apt-get -o Acquire::Retries=3 update \
  && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    ca-certificates \
    curl \
    jq \
    mailcap \
    media-types \
    poppler-utils \
    tidy \
    tzdata \
    unrtf \
    wv \
  && rm -rf /var/lib/apt/lists/*

COPY install.sh /tmp/install.sh
RUN bash /tmp/install.sh "${MATTERMOST_VERSION}" "${MATTERMOST_USER}" "${MATTERMOST_UID}" "${MATTERMOST_GID}" \
  && rm /tmp/install.sh

COPY --chmod=755 signin_log.sh /usr/local/bin/signin_log.sh
COPY --chmod=644 signin_log.jq /usr/local/lib/signin_log.jq

ENV PATH="/mattermost/bin:${PATH}" \
  MM_SERVICESETTINGS_ENABLELOCALMODE="true" \
  MM_INSTALL_TYPE="docker"

USER ${MATTERMOST_UID}:${MATTERMOST_GID}
WORKDIR /mattermost
EXPOSE 8065 8067 8074
ENTRYPOINT ["/usr/local/bin/signin_log.sh", "/usr/local/lib/signin_log.jq"]
CMD ["/mattermost/bin/mattermost"]
