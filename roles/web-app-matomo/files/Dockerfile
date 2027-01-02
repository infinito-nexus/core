ARG MATOMO_IMAGE
ARG MATOMO_VERSION
FROM ${MATOMO_IMAGE}:${MATOMO_VERSION}

ARG MATOMO_OIDC_PLUGIN_SOURCE
ARG MATOMO_OIDC_PLUGIN_ARCHIVE
ARG MATOMO_RELEASE_DIR
ARG MATOMO_RUNTIME_OWNER
ARG MATOMO_RETENTION_PROGRAM

RUN install -d -o www-data -g www-data /var/www/html/tmp

RUN set -eux; \
	curl -fsSL --connect-timeout 5 --max-time 300 --retry 3 --retry-all-errors --retry-delay 2 -o /tmp/oidc-plugin.tar.gz "${MATOMO_OIDC_PLUGIN_ARCHIVE}"; \
	install -d "${MATOMO_OIDC_PLUGIN_SOURCE}"; \
	tar --strip-components=1 -xzf /tmp/oidc-plugin.tar.gz -C "${MATOMO_OIDC_PLUGIN_SOURCE}"; \
	rm /tmp/oidc-plugin.tar.gz; \
	test -f "${MATOMO_OIDC_PLUGIN_SOURCE}/plugin.json"

RUN printf '[General]\nenable_auto_update = 0\n' > "${MATOMO_RELEASE_DIR}/config/common.config.ini.php"

COPY first_start.sh /usr/local/bin/first_start.sh
RUN chmod 0755 /usr/local/bin/first_start.sh
COPY visit_retention.php ${MATOMO_RETENTION_PROGRAM}
ENV MATOMO_RELEASE_DIR=${MATOMO_RELEASE_DIR} MATOMO_RUNTIME_OWNER=${MATOMO_RUNTIME_OWNER}
ENTRYPOINT ["/usr/local/bin/first_start.sh", "/entrypoint.sh"]
CMD ["apache2-foreground"]
