#!/usr/bin/env bash
# Param config.yml: file beside it that names the nodes
# Param wazuh-certificates: folder beside it that receives the CA, the admin and one pair per node
# Param WAZUH_CA_DIR: folder that receives the private key of the CA
# Param STUB_TOOL_STATUS: exit status after the files are written
set -eu
[ "$*" = -A ]
folder="$(dirname "$0")"
mkdir "${folder}/wazuh-certificates" "${WAZUH_CA_DIR:?}"
write() {
	echo "new $1" >"${folder}/wazuh-certificates/$1"
}
echo "new root-ca.key" >"${WAZUH_CA_DIR}/root-ca.key"
write root-ca.pem
write admin.pem
write admin-key.pem
while read -r _ key node; do
	[ "${key}" = name: ] || continue
	write "${node}.pem"
	write "${node}-key.pem"
done <"${folder}/config.yml"
exit "${STUB_TOOL_STATUS:?}"
