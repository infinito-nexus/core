ARG MOODLE_BASE_IMAGE
ARG MOODLE_BASE_TAG
ARG MOODLE_NGINX_BASE_IMAGE
ARG MOODLE_NGINX_BASE_TAG

FROM ${MOODLE_BASE_IMAGE}:${MOODLE_BASE_TAG} AS moodle

ARG MOODLE_CODE_DIR
ARG MOODLE_DATA_DIR
ARG MOODLE_LOCAL_CACHE_DIR
ARG MOODLE_RUNTIME_USER
ARG MOODLE_OIDC_ENABLED
ARG MOODLE_OIDC_PLUGIN_RELPATH
ARG MOODLE_MCP_ENABLED
ARG MOODLE_MCP_PLUGIN_RELPATH
ARG MOODLE_MCP_PLUGIN_ARCHIVE_URL
ARG MOODLE_OIDC_PLUGIN_ARCHIVE_URL
ARG MOODLE_OBJECTFS_ENABLED
ARG MOODLE_OBJECTFS_PLUGIN_RELPATH
ARG MOODLE_OBJECTFS_PLUGIN_ARCHIVE_URL
ARG MOODLE_MFA_ENFORCE_PLUGIN_RELPATH
ARG MOODLE_RELEASE
ARG MOODLE_TARBALL_URL
ARG MOODLE_VERSION_FILE
ARG MOODLE_AUTH_SUBDIR
ARG MOODLE_WEBSERVICE_SUBDIR
ARG MOODLE_ADMIN_TOOL_SUBDIR
ARG MOODLE_CLI_RELPATH
ARG MOODLE_RELEASE_LIB
ARG MOODLE_TRANSIT_SCRIPT
ARG MOODLE_SITE_RELEASE_SCRIPT
ARG MOODLE_TRANSIT_DIR
ARG MOODLE_TRANSIT_RELEASE
ARG MOODLE_TRANSIT_TARBALL_URL
ARG MOODLE_UPGRADE_PATH

ENV MOODLE_CODE_DIR=${MOODLE_CODE_DIR} \
    MOODLE_DATA_DIR=${MOODLE_DATA_DIR} \
    MOODLE_LOCAL_CACHE_DIR=${MOODLE_LOCAL_CACHE_DIR} \
    MOODLE_RUNTIME_USER=${MOODLE_RUNTIME_USER} \
    MOODLE_OIDC_PLUGIN_RELPATH=${MOODLE_OIDC_PLUGIN_RELPATH} \
    MOODLE_MCP_PLUGIN_RELPATH=${MOODLE_MCP_PLUGIN_RELPATH} \
    MOODLE_MCP_PLUGIN_ARCHIVE_URL=${MOODLE_MCP_PLUGIN_ARCHIVE_URL} \
    MOODLE_OIDC_PLUGIN_ARCHIVE_URL=${MOODLE_OIDC_PLUGIN_ARCHIVE_URL} \
    MOODLE_OBJECTFS_PLUGIN_RELPATH=${MOODLE_OBJECTFS_PLUGIN_RELPATH} \
    MOODLE_OBJECTFS_PLUGIN_ARCHIVE_URL=${MOODLE_OBJECTFS_PLUGIN_ARCHIVE_URL} \
    MOODLE_RELEASE=${MOODLE_RELEASE} \
    MOODLE_TARBALL_URL=${MOODLE_TARBALL_URL} \
    MOODLE_VERSION_FILE=${MOODLE_VERSION_FILE} \
    MOODLE_AUTH_SUBDIR=${MOODLE_AUTH_SUBDIR} \
    MOODLE_WEBSERVICE_SUBDIR=${MOODLE_WEBSERVICE_SUBDIR} \
    MOODLE_ADMIN_TOOL_SUBDIR=${MOODLE_ADMIN_TOOL_SUBDIR} \
    MOODLE_CLI_RELPATH=${MOODLE_CLI_RELPATH} \
    MOODLE_RELEASE_LIB=${MOODLE_RELEASE_LIB} \
    MOODLE_SITE_RELEASE_SCRIPT=${MOODLE_SITE_RELEASE_SCRIPT} \
    MOODLE_TRANSIT_DIR=${MOODLE_TRANSIT_DIR} \
    MOODLE_TRANSIT_RELEASE=${MOODLE_TRANSIT_RELEASE} \
    MOODLE_TRANSIT_TARBALL_URL=${MOODLE_TRANSIT_TARBALL_URL} \
    MOODLE_UPGRADE_PATH=${MOODLE_UPGRADE_PATH}

# hadolint ignore=DL3008
RUN rm -rf /var/lib/apt/lists/* \
 && apt-get -o Acquire::Retries=3 update \
 && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
      ca-certificates \
      curl \
      file \
      gosu \
      jq \
      libfreetype6-dev \
      libicu-dev \
      libjpeg-dev \
      libldap2-dev \
      libonig-dev \
      libpng-dev \
      libpq-dev \
      libwebp-dev \
      libxml2-dev \
      libxslt1-dev \
      libzip-dev \
      msmtp \
      msmtp-mta \
      patch \
      unzip \
 && rm -rf /var/lib/apt/lists/*

RUN docker-php-ext-configure gd --with-freetype --with-jpeg --with-webp \
 && docker-php-ext-configure intl \
 && docker-php-ext-configure ldap \
 && docker-php-ext-install -j"$(nproc)" \
      exif \
      gd \
      intl \
      ldap \
      mysqli \
      opcache \
      pgsql \
      pdo_mysql \
      pdo_pgsql \
      soap \
      xsl \
      zip

COPY build/php-conf/opcache-recommended.ini /usr/local/etc/php/conf.d/opcache-recommended.ini
COPY build/php-conf/moodle-runtime.ini      /usr/local/etc/php/conf.d/moodle-runtime.ini
COPY build/php-conf/zz-moodle-pool.conf     /usr/local/etc/php-fpm.d/zz-moodle-pool.conf

COPY --from=composer:2 /usr/bin/composer /usr/bin/composer

COPY build/install/moodle/source.sh /tmp/install-moodle-source.sh
RUN bash /tmp/install-moodle-source.sh && rm /tmp/install-moodle-source.sh

COPY build/moodle/release.sh ${MOODLE_RELEASE_LIB}
COPY build/install/moodle/upgrade-path.sh /tmp/install-moodle-upgrade-path.sh
RUN bash /tmp/install-moodle-upgrade-path.sh && rm /tmp/install-moodle-upgrade-path.sh

COPY build/install/auth-oidc.sh /tmp/install-auth-oidc.sh
RUN if [ "${MOODLE_OIDC_ENABLED}" = "1" ] || [ "${MOODLE_OIDC_ENABLED}" = "true" ]; then \
      bash /tmp/install-auth-oidc.sh; \
    fi \
 && rm /tmp/install-auth-oidc.sh

COPY build/install/webservice-mcp.sh /tmp/install-webservice-mcp.sh
RUN if [ "${MOODLE_MCP_ENABLED}" = "1" ] || [ "${MOODLE_MCP_ENABLED}" = "true" ]; then \
      bash /tmp/install-webservice-mcp.sh; \
    fi \
 && rm /tmp/install-webservice-mcp.sh

COPY build/install/tool-objectfs.sh /tmp/install-tool-objectfs.sh
COPY build/patch/tool-objectfs-path-style.patch /tmp/tool-objectfs-path-style.patch
RUN if [ "${MOODLE_OBJECTFS_ENABLED}" = "1" ] || [ "${MOODLE_OBJECTFS_ENABLED}" = "true" ]; then \
      MOODLE_OBJECTFS_PATCH_PATH=/tmp/tool-objectfs-path-style.patch \
      bash /tmp/install-tool-objectfs.sh; \
    fi \
 && rm /tmp/install-tool-objectfs.sh /tmp/tool-objectfs-path-style.patch

COPY build/local/mfaenforce ${MOODLE_CODE_DIR}/${MOODLE_MFA_ENFORCE_PLUGIN_RELPATH}
COPY build/config.php ${MOODLE_CODE_DIR}/config.php

COPY build/install/moodle/permissions.sh /tmp/install-moodle-permissions.sh
RUN bash /tmp/install-moodle-permissions.sh && rm /tmp/install-moodle-permissions.sh

COPY build/moodle/site-release.php ${MOODLE_SITE_RELEASE_SCRIPT}
COPY build/moodle/transit.sh ${MOODLE_TRANSIT_SCRIPT}
COPY build/moodle/entrypoint.sh /usr/local/bin/moodle-entrypoint.sh
RUN chmod 0644 ${MOODLE_SITE_RELEASE_SCRIPT} \
 && chmod 0755 ${MOODLE_TRANSIT_SCRIPT} /usr/local/bin/moodle-entrypoint.sh

ENTRYPOINT ["/usr/local/bin/moodle-entrypoint.sh"]
CMD ["php-fpm"]

FROM ${MOODLE_NGINX_BASE_IMAGE}:${MOODLE_NGINX_BASE_TAG} AS nginx

ARG MOODLE_WEBROOT_DIR

COPY --from=moodle ${MOODLE_WEBROOT_DIR} ${MOODLE_WEBROOT_DIR}
