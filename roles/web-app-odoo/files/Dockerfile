ARG ODOO_IMAGE
ARG ODOO_VERSION
ARG ODOO_ENTRYPOINT_SCRIPT_HOST_REL
ARG ODOO_ENTRYPOINT_SCRIPT_DOCKER

FROM ${ODOO_IMAGE}:${ODOO_VERSION}
ARG ODOO_ENTRYPOINT_SCRIPT_HOST_REL
ARG ODOO_ENTRYPOINT_SCRIPT_DOCKER

USER root

RUN rm -rf /var/lib/apt/lists/* \
    && apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
    libxml2-dev \
    libxmlsec1-dev \
    libxmlsec1-openssl \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

COPY pip/ /tmp/pip/

RUN pip3 install --no-cache-dir --break-system-packages -r /tmp/pip/requirements.txt

RUN pip3 install --no-cache-dir --break-system-packages --no-deps \
    -r /tmp/pip/requirements-no-deps.txt \
    && rm -rf /tmp/pip

# nocheck: users-from-meta the odoo.deb postinst picks the odoo uid at image build, no upstream file states it
RUN mkdir -p /var/log/odoo && \
    chown -R odoo:odoo /var/log/odoo

COPY volumes/addons/ /mnt/custom-addons/

COPY ${ODOO_ENTRYPOINT_SCRIPT_HOST_REL} ${ODOO_ENTRYPOINT_SCRIPT_DOCKER}
COPY volumes/entrypoint/ /usr/local/lib/odoo-entrypoint/
RUN chmod +x "${ODOO_ENTRYPOINT_SCRIPT_DOCKER}" \
    && ln -sf "${ODOO_ENTRYPOINT_SCRIPT_DOCKER}" /usr/local/bin/entrypoint-odoo

# nocheck: users-from-meta the odoo.deb postinst picks the odoo uid at image build, no upstream file states it
USER odoo

ENTRYPOINT ["/usr/local/bin/entrypoint-odoo"]
CMD ["odoo"]
