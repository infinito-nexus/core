ARG DRUPAL_IMAGE
ARG DRUPAL_VERSION

FROM ${DRUPAL_IMAGE}:${DRUPAL_VERSION}

ARG DRUPAL_PHPREDIS_VERSION
ARG DRUPAL_VERSION
ARG DRUPAL_WEB_USER

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN rm -rf /var/lib/apt/lists/* \
  && apt-get -o Acquire::Retries=3 update \
  && apt-get -o Acquire::Retries=3 install -y --no-install-recommends mariadb-client \
  && rm -rf /var/lib/apt/lists/*

RUN : "${DRUPAL_PHPREDIS_VERSION:?}" \
  && pecl install "redis-${DRUPAL_PHPREDIS_VERSION}" \
  && docker-php-ext-enable redis \
  && rm -rf /tmp/pear

WORKDIR /opt/drupal

COPY drupal/composer.json ./
COPY drupal/composer.lock.json ./composer.lock
RUN rm -rf vendor web/core \
  && chown -R root:root web \
  && composer install --no-dev --no-interaction --no-progress --optimize-autoloader \
  && composer clear-cache \
  && grep -F "const VERSION = '${DRUPAL_VERSION%%-*}';" web/core/lib/Drupal.php \
  && rm web/core/authorize.php web/core/install.php web/core/rebuild.php web/update.php

COPY php/administrator.php php/blockers.php ./
COPY drupal/apache.conf /etc/apache2/conf-enabled/infinito.conf
COPY --chmod=0755 shell/infinito-drupal.sh /usr/local/bin/infinito-drupal
COPY drupal/infinito_sso/ web/modules/custom/infinito_sso/
COPY drupal/recipe/ recipes/infinito/
COPY php/settings.php web/sites/default/settings.php

RUN : "${DRUPAL_WEB_USER:?}" \
  && install -d -o "${DRUPAL_WEB_USER}" -g "${DRUPAL_WEB_USER}" cache config private web/sites/default/files \
  && find composer.lock web/.htaccess web/index.php web/modules/custom web/sites/default/settings.php -type f -print0 \
    | sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16 > build-id
