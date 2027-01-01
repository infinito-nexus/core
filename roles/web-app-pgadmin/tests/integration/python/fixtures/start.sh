#!/bin/bash
# Env: IMAGE the root of the image; PGADMIN_* of the env file; DEFAULT_CONFIG the path without it.
set -euo pipefail
config="${IMAGE}${PGADMIN_CUSTOM_CONFIG_DISTRO_FILE:-${DEFAULT_CONFIG}}"
if [[ ! -s "${config}" ]]; then
	echo "MFA_ENABLED = ${PGADMIN_CONFIG_MFA_ENABLED}" >"${config}"
fi
: >"${IMAGE}/var/lib/pgadmin/pgadmin4.db"
echo "listens on ${PGADMIN_LISTEN_PORT:?the env file of a pod has to name the port}"
