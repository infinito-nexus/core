#!/bin/bash
set -euo pipefail

PIPE=/tmp/infinito-stdout
SITE_DIR="/omd/sites/${CMK_SITE_ID}"

rm -f "${PIPE}"
mkfifo -m 0620 "${PIPE}"
chgrp --reference="${SITE_DIR}" "${PIPE}"
while :; do cat || sleep 1; done <>"${PIPE}" &

for log in apache/access_log apache/error_log security.log web.log; do
	path="${SITE_DIR}/var/log/${log}"
	if [ -f "${path}" ] && [ ! -L "${path}" ]; then
		mv -T --backup=numbered "${path}" "${path}.old"
	fi
	ln -sfT "${PIPE}" "${path}"
done

install -m 0644 -T /etc/infinito/logs-to-stdout.conf \
	"${SITE_DIR}/etc/apache/conf.d/infinito_logs_to_stdout.conf"
