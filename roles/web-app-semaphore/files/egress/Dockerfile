ARG SEMAPHORE_EGRESS_BASE_IMAGE
FROM ${SEMAPHORE_EGRESS_BASE_IMAGE}

ARG SEMAPHORE_EGRESS_TLS_CERT
ARG SEMAPHORE_EGRESS_TLS_KEY
ARG SEMAPHORE_EGRESS_KEY_GROUP
ARG SEMAPHORE_EGRESS_SNI_HELPER

RUN rm -rf /var/lib/apt/lists/* \
 && apt-get -o Acquire::Retries=3 update \
 && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
      squid-openssl openssl \
 && rm -rf /var/lib/apt/lists/* \
 && openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=semaphore-egress" \
      -keyout "${SEMAPHORE_EGRESS_TLS_KEY}" -out "${SEMAPHORE_EGRESS_TLS_CERT}" \
 && chown "root:${SEMAPHORE_EGRESS_KEY_GROUP}" "${SEMAPHORE_EGRESS_TLS_KEY}" \
 && chmod 0440 "${SEMAPHORE_EGRESS_TLS_KEY}"

COPY --chmod=0755 entrypoint.sh /usr/local/bin/entrypoint.sh
COPY --chmod=0755 sni_sent.sh ${SEMAPHORE_EGRESS_SNI_HELPER}

ARG SEMAPHORE_EGRESS_SOURCES_DIGEST
LABEL nexus.infinito.semaphore.egress.sources="${SEMAPHORE_EGRESS_SOURCES_DIGEST}"

ENTRYPOINT ["entrypoint.sh"]
CMD ["-f", "/etc/squid/squid.conf", "-NYC"]
