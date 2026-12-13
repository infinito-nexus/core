FROM debian:13.7-slim

RUN apt-get -o Acquire::Retries=3 update \
	&& DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
		systemd systemd-sysv libnss-myhostname python3 iproute2 dnsutils curl nftables \
	&& rm -rf /var/lib/apt/lists/* \
	&& systemctl mask getty.target console-getty.service getty-static.service getty@.service tmp.mount \
	&& (grep -q myhostname /etc/nsswitch.conf || sed -i "s/^hosts:.*/& myhostname/" /etc/nsswitch.conf)

STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
