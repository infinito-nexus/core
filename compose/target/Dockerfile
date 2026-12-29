ARG INFINITO_PARENT_IMAGE
FROM ${INFINITO_PARENT_IMAGE}

ARG INFINITO_APT_UBUNTU_MIRRORS
ARG INFINITO_APT_UBUNTU_PORTS_MIRRORS

COPY --from=install apt-mirrors.sh dnf-mirrors.sh /tmp/target-mirrors/
COPY init.sh /tmp/target-init.sh
RUN /bin/bash /tmp/target-mirrors/apt-mirrors.sh && \
  /bin/bash /tmp/target-mirrors/dnf-mirrors.sh && \
  /bin/sh /tmp/target-init.sh && \
  rm -rf /tmp/target-init.sh /tmp/target-mirrors

ENV container=docker
STOPSIGNAL SIGRTMIN+3

ENTRYPOINT ["/bin/sh", "-c", "mount --make-rshared / && exec /sbin/init"]
