ARG SNIPE_IT_IMAGE
ARG SNIPE_IT_VERSION
FROM ${SNIPE_IT_IMAGE}:${SNIPE_IT_VERSION}

ARG SNIPE_IT_LOGIN_RBAC_CONTEXT
ARG SNIPE_IT_WEB_USER

RUN grep -qF 'php artisan migrate --force' /startup.sh && \
    grep -qF 'httpd -DNO_DETACH' /startup.sh && \
    sed -i \
        -e 's#php artisan migrate --force#php artisan migrate --force --isolated#' \
        -e 's#httpd -DNO_DETACH#httpd -DFOREGROUND#' \
        /startup.sh

RUN printf 'SetEnvIf X-Forwarded-Preferred-Username "^(.+)$" INFINITO_SSO_USER=$1\nSetEnvIf X-Forwarded-Groups "^(.+)$" INFINITO_SSO_GROUPS=$1\nSetEnvIfExpr "-z env(\047INFINITO_SSO_PROXY_SECRET\047) || req(\047X-Infinito-Sso-Proxy\047) != env(\047INFINITO_SSO_PROXY_SECRET\047)" !INFINITO_SSO_USER !INFINITO_SSO_GROUPS\n' > /etc/apache2/conf.d/infinito-sso.conf

ARG SNIPE_IT_TRUSTED_PROXIES
ENV SNIPE_IT_TRUSTED_PROXIES=${SNIPE_IT_TRUSTED_PROXIES}

COPY infinito-log.conf /etc/apache2/conf.d/infinito-log.conf

RUN ln -sf /dev/stdout /var/log/apache2/access.log && \
    ln -sf /dev/stderr /var/log/apache2/error.log

COPY --chown=${SNIPE_IT_WEB_USER}:${SNIPE_IT_WEB_USER} ${SNIPE_IT_LOGIN_RBAC_CONTEXT} /opt/infinito/snipe-it-login-rbac

USER ${SNIPE_IT_WEB_USER}
RUN composer config repositories.infinito-login-rbac '{"type": "path", "url": "/opt/infinito/snipe-it-login-rbac", "options": {"symlink": false}}' \
    && COMPOSER_HOME="$(mktemp -d)" \
    && export COMPOSER_HOME \
    && composer config --global use-github-api false \
    && composer require --no-interaction --no-scripts --no-audit --update-no-dev infinito/snipe-it-login-rbac:1.0.0 \
    && rm -rf "$COMPOSER_HOME" \
    && php artisan clear-compiled --no-ansi \
    && php artisan package:discover --no-ansi \
    && php -r '$manifest = require "bootstrap/cache/packages.php"; if (empty($manifest["infinito/snipe-it-login-rbac"]["providers"])) { fwrite(STDERR, "package:discover wrote no providers for infinito/snipe-it-login-rbac into bootstrap/cache/packages.php\n"); exit(1); }'
USER root
