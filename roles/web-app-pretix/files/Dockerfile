ARG PRETIX_BASE_IMAGE
ARG PRETIX_BASE_VERSION
FROM ${PRETIX_BASE_IMAGE}:${PRETIX_BASE_VERSION}

ARG PRETIX_USER
ARG PRETIX_UID
ARG PRETIX_GID

RUN curl -fsSL --connect-timeout 5 --max-time 300 https://deb.nodesource.com/setup_22.x | bash - && \
    rm -rf /var/lib/apt/lists/* && \
    apt-get -o Acquire::Retries=3 update && \
    apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
            build-essential \
            gettext \
            git \
            libffi-dev \
            libjpeg-dev \
            libmemcached-dev \
            libpq-dev \
            libssl-dev \
            libxml2-dev \
            libxslt1-dev \
            locales \
            nginx \
            python3-virtualenv \
            python3-dev \
            sudo \
            supervisor \
            libmaxminddb0 \
            libmaxminddb-dev \
            zlib1g-dev \
            nodejs && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/* && \
    dpkg-reconfigure locales && \
    locale-gen C.UTF-8 && \
    /usr/sbin/update-locale LANG=C.UTF-8 && \
    mkdir /etc/pretix && \
    mkdir /data && \
    groupadd --gid "${PRETIX_GID}" "${PRETIX_USER}" && \
    useradd -ms /bin/bash -d /pretix --uid "${PRETIX_UID}" --gid "${PRETIX_GID}" "${PRETIX_USER}" && \
    chmod 0755 /pretix && \
    echo "${PRETIX_USER} ALL=(ALL) NOPASSWD:SETENV: /usr/bin/supervisord" >> /etc/sudoers && \
    mkdir /static && \
    mkdir /etc/supervisord

ENV LC_ALL=C.UTF-8 \
    DJANGO_SETTINGS_MODULE=production_settings

COPY deployment/docker/pretix.bash /usr/local/bin/pretix
COPY deployment/docker/supervisord /etc/supervisord
COPY deployment/docker/supervisord.all.conf /etc/supervisord.all.conf
COPY deployment/docker/supervisord.web.conf /etc/supervisord.web.conf
COPY deployment/docker/nginx.conf /etc/nginx/nginx.conf
COPY deployment/docker/nginx-max-body-size.conf /etc/nginx/conf.d/nginx-max-body-size.conf
COPY deployment/docker/production_settings.py /pretix/src/production_settings.py
COPY pyproject.toml /pretix/pyproject.toml
COPY _build /pretix/_build
COPY src /pretix/src
COPY package.json /pretix/package.json
COPY package-lock.json /pretix/package-lock.json
COPY tsconfig.json /pretix/tsconfig.json
COPY vite.config.ts /pretix/vite.config.ts

RUN pip3 install -U \
        pip \
        setuptools && \
    cd /pretix && \
    PRETIX_DOCKER_BUILD=TRUE pip3 install \
        -e ".[memcached]" \
        gunicorn django-extensions ipython && \
    rm -rf ~/.cache/pip

ARG PRETIX_OIDC_PLUGIN_VERSION
RUN pip3 install --no-cache-dir "pretix-oidc==${PRETIX_OIDC_PLUGIN_VERSION}" PySocks && \
    rm -rf ~/.cache/pip

RUN chmod +x /usr/local/bin/pretix && \
    rm /etc/nginx/sites-enabled/default && \
    cd /pretix/src && \
    rm -f pretix.cfg && \
    mkdir -p data && \
    chown -R "${PRETIX_UID}:${PRETIX_GID}" /pretix /data data && \
    sudo -u "${PRETIX_USER}" make production

ARG PRETIX_SOURCE_VERSION
LABEL org.opencontainers.image.version="${PRETIX_SOURCE_VERSION}"

USER ${PRETIX_UID}:${PRETIX_GID}
VOLUME ["/etc/pretix", "/data"]
EXPOSE 80
ENTRYPOINT ["pretix"]
CMD ["all"]
