ARG ANUBIS_IMAGE
ARG ANUBIS_VERSION
ARG OPENRESTY_IMAGE
ARG OPENRESTY_VERSION

FROM ${ANUBIS_IMAGE}:${ANUBIS_VERSION} AS anubis

FROM ${OPENRESTY_IMAGE}:${OPENRESTY_VERSION}

ARG ANUBIS_USER
ARG ANUBIS_SOCKET_DIR
ARG ANUBIS_POLICY_FILE

RUN install -d -m 0755 "$(dirname "${ANUBIS_POLICY_FILE}")" && install -d -m 0755 -o "${ANUBIS_USER}" "${ANUBIS_SOCKET_DIR}"

COPY --from=anubis /ko-app/anubis /usr/local/bin/anubis
COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh
COPY --chmod=0644 policy.yml ${ANUBIS_POLICY_FILE}

ARG ANUBIS_SOURCES_DIGEST
LABEL nexus.infinito.anubis.sources="${ANUBIS_SOURCES_DIGEST}"

USER ${ANUBIS_USER}
STOPSIGNAL SIGTERM
ENTRYPOINT ["entrypoint.sh"]
CMD ["anubis", "-target="]
