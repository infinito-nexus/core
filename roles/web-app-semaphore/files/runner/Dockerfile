ARG SEMAPHORE_BUILDER_IMAGE
ARG SEMAPHORE_RUNNER_BASE_IMAGE

FROM scratch AS sources

ADD sources.tar /

FROM ${SEMAPHORE_RUNNER_BASE_IMAGE} AS semaphore-source

ARG SEMAPHORE_SOURCE_URL
ARG SEMAPHORE_SOURCE_SHA256

ADD --checksum=sha256:${SEMAPHORE_SOURCE_SHA256} ${SEMAPHORE_SOURCE_URL} /tmp/semaphore-src.tar.gz
# nocheck: upstream-patch  TODO(semaphoreui/semaphore#4494): files/runner/patch/ makes the runner honour HTTPS_PROXY and lets a one-off runner exit after its job; drop this stage and the semaphore build stage at the release that contains both and copy the binary from the server image again
RUN --mount=type=bind,from=sources,source=files/shell/runner,target=/tmp/sources/files/shell/runner \
    --mount=type=bind,from=sources,source=files/runner/patch,target=/tmp/sources/files/runner/patch \
    bash /tmp/sources/files/shell/runner/build.sh semaphore /tmp/semaphore-src.tar.gz /usr/local/src/semaphore \
    && rm /tmp/semaphore-src.tar.gz

FROM ${SEMAPHORE_BUILDER_IMAGE} AS semaphore

ARG SEMAPHORE_VERSION

COPY --from=semaphore-source /usr/local/src/semaphore /go/src/semaphore
WORKDIR /go/src/semaphore
RUN CGO_ENABLED=0 go build -tags netgo \
        -ldflags "-s -w -X github.com/semaphoreui/semaphore/util.Ver=${SEMAPHORE_VERSION}" \
        -o /usr/local/bin/semaphore ./cli

FROM scratch AS export-tools

ARG SEMAPHORE_AGE_URL
ARG SEMAPHORE_KEEPASSXC_URL

ADD ${SEMAPHORE_AGE_URL} /age.tar.gz
ADD ${SEMAPHORE_KEEPASSXC_URL} /keepassxc.AppImage

FROM ${SEMAPHORE_RUNNER_BASE_IMAGE} AS opentofu

ARG SEMAPHORE_OPENTOFU_URL
ARG SEMAPHORE_OPENTOFU_SHA256
ARG SEMAPHORE_OPENTOFU_PLATFORM

ADD ${SEMAPHORE_OPENTOFU_URL} /tmp/opentofu.tar.gz
RUN --mount=type=bind,from=sources,source=files/shell/opentofu,target=/tmp/sources/files/shell/opentofu \
    --mount=type=bind,from=sources,source=files/opentofu,target=/tmp/sources/files/opentofu \
    bash /tmp/sources/files/shell/opentofu/build.sh install /tmp/opentofu.tar.gz "${SEMAPHORE_OPENTOFU_SHA256}" /usr/local/bin/tofu \
    && rm /tmp/opentofu.tar.gz \
    && bash /tmp/sources/files/shell/opentofu/build.sh mirror /tmp/sources/files/opentofu "${SEMAPHORE_OPENTOFU_PLATFORM}"

FROM opentofu AS opentofu-check

RUN --network=none \
    --mount=type=bind,from=sources,source=files/shell/opentofu,target=/tmp/sources/files/shell/opentofu \
    --mount=type=bind,from=sources,source=files/opentofu,target=/tmp/sources/files/opentofu \
    bash /tmp/sources/files/shell/opentofu/build.sh validate /tmp/sources/files/opentofu \
        > /usr/local/share/opentofu/validated

FROM ${SEMAPHORE_RUNNER_BASE_IMAGE}

ARG SEMAPHORE_RUNNER_REPOSITORY
ARG SEMAPHORE_AGE_SHA256
ARG SEMAPHORE_KEEPASSXC_SHA256
ARG SEMAPHORE_SANDBOX_ENTRYPOINT

COPY --from=semaphore /usr/local/bin/semaphore /usr/local/bin/semaphore
COPY --from=opentofu /usr/local/bin/tofu /usr/local/bin/tofu
COPY --from=opentofu /usr/local/share/opentofu/providers /usr/local/share/opentofu/providers
COPY --from=opentofu-check /usr/local/share/opentofu/validated /usr/local/share/opentofu/validated

RUN rm -rf "${INFINITO_SRC_DIR}/roles/web-app-semaphore"
COPY --from=sources / ${INFINITO_SRC_DIR}/roles/web-app-semaphore/

RUN --mount=type=bind,from=export-tools,target=/tmp/export-tools \
    bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/opentofu/build.sh" runtime \
    && bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/opentofu/build.sh" \
        install /tmp/export-tools/age.tar.gz "${SEMAPHORE_AGE_SHA256}" /usr/local/bin/age \
    && bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/opentofu/build.sh" \
        install /tmp/export-tools/keepassxc.AppImage "${SEMAPHORE_KEEPASSXC_SHA256}" /usr/local/bin/keepassxc-cli

RUN bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/runner/build.sh" shared "${SEMAPHORE_RUNNER_REPOSITORY}" \
    && bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/runner/build.sh" roles \
    && bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/runner/build.sh" release /usr/local/share/semaphore-runner

RUN bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/runner/build.sh" sandbox "${SEMAPHORE_SANDBOX_ENTRYPOINT}"

ARG SEMAPHORE_RUNNER_USER
ARG SEMAPHORE_RUNNER_UID
ARG SEMAPHORE_RUNNER_GID
ARG SEMAPHORE_RUNNER_TMP
RUN bash "${INFINITO_SRC_DIR}/roles/web-app-semaphore/files/shell/runner/build.sh" account \
        "${SEMAPHORE_RUNNER_USER}" "${SEMAPHORE_RUNNER_UID}" "${SEMAPHORE_RUNNER_GID}" "${SEMAPHORE_RUNNER_TMP}"

ARG SEMAPHORE_RUNNER_BASE_IMAGE
ARG SEMAPHORE_RUNNER_DOCKERFILE_DIGEST
ARG SEMAPHORE_RUNNER_REPOSITORY_DIGEST
ARG SEMAPHORE_RUNNER_INPUTS_DIGEST

# nocheck: healthcheck-timing-override  NONE drops the systemd probe of the Infinito.Nexus base image; the runner runs no systemd and opens no port
HEALTHCHECK NONE
STOPSIGNAL SIGTERM
LABEL nexus.infinito.semaphore.runner.base="${SEMAPHORE_RUNNER_BASE_IMAGE}" \
      nexus.infinito.semaphore.runner.dockerfile="${SEMAPHORE_RUNNER_DOCKERFILE_DIGEST}" \
      nexus.infinito.semaphore.runner.repository="${SEMAPHORE_RUNNER_REPOSITORY_DIGEST}" \
      nexus.infinito.semaphore.runner.inputs="${SEMAPHORE_RUNNER_INPUTS_DIGEST}"
USER ${SEMAPHORE_RUNNER_UID}:${SEMAPHORE_RUNNER_GID}
WORKDIR /home/${SEMAPHORE_RUNNER_USER}

ENTRYPOINT ["/usr/local/bin/semaphore", "runner", "start", "--no-config"]
CMD []
