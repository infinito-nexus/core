#!/usr/bin/env bash
set -euo pipefail

unset CURL_CA_BUNDLE SSL_CERT_FILE REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS

: "${WAZUH_CERTS_TOOL_URL:?WAZUH_CERTS_TOOL_URL must name the wazuh-certs-tool.sh release to download}"
: "${WAZUH_SERVICE_GID:?WAZUH_SERVICE_GID must name the group the Wazuh services read their certificates through}"

config_src="/config/certs.yml"
out_dir="/certificates"

work_dir="$(mktemp -d)"
trap 'rm -rf "${work_dir}"' EXIT

if ! curl --connect-timeout 10 --max-time 120 --fail --silent --show-error --location \
  --retry 5 --retry-delay 5 --retry-all-errors \
  --output "${work_dir}/wazuh-certs-tool.sh" "${WAZUH_CERTS_TOOL_URL}"; then
  echo "ERROR: downloading ${WAZUH_CERTS_TOOL_URL} failed; no certificates were generated" >&2
  exit 1
fi

cp "${config_src}" "${work_dir}/config.yml"
WAZUH_CA_DIR="${work_dir}/wazuh-ca" bash "${work_dir}/wazuh-certs-tool.sh" -A

issued="${work_dir}/wazuh-certificates"
for existing in "${out_dir}"/*; do
  [ -e "${existing}" ] || continue
  [ -e "${issued}/$(basename "${existing}")" ] || rm -f "${existing}"
done

cp "${issued}"/*.pem "${out_dir}/"
chown "0:${WAZUH_SERVICE_GID}" "${out_dir}"/*.pem
chmod 0640 "${out_dir}"/*.pem
chown 0:0 "${out_dir}/admin.pem" "${out_dir}/admin-key.pem"
chmod 0600 "${out_dir}/admin.pem" "${out_dir}/admin-key.pem"
chmod 0750 "${out_dir}"

echo "Wazuh certificates written to ${out_dir}"
