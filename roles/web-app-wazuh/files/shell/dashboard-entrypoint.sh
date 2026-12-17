#!/usr/bin/env bash
set -euo pipefail

: "${WAZUH_DASHBOARD_CONFIG_SOURCE:?WAZUH_DASHBOARD_CONFIG_SOURCE must name the mounted opensearch_dashboards.yml}"
: "${WAZUH_DASHBOARD_ROOT_CA:?WAZUH_DASHBOARD_ROOT_CA must name the mounted root-ca.pem}"
: "${WAZUH_DASHBOARD_CERT_SOURCE:?WAZUH_DASHBOARD_CERT_SOURCE must name the mounted dashboard certificate}"
: "${WAZUH_DASHBOARD_KEY_SOURCE:?WAZUH_DASHBOARD_KEY_SOURCE must name the mounted dashboard key}"

config=/usr/share/wazuh-dashboard/config

place() {
  install -o root -g wazuh-dashboard -m 0640 "$1" "${config}/$2"
}

# Exception: the image rewrites opensearch_dashboards.yml in place on every start and refuses a file that is not root's and group-readable, so the read-only mount is copied, not mounted at its final path.
place "${WAZUH_DASHBOARD_CONFIG_SOURCE}" opensearch_dashboards.yml
install -d -o root -g wazuh-dashboard -m 0750 "${config}/certs"
place "${WAZUH_DASHBOARD_ROOT_CA}" certs/indexer-ca.pem
place "${WAZUH_DASHBOARD_ROOT_CA}" certs/manager-ca.pem
place "${WAZUH_DASHBOARD_CERT_SOURCE}" certs/dashboard.pem
place "${WAZUH_DASHBOARD_KEY_SOURCE}" certs/dashboard-key.pem

if [ -f "${config}/opensearch_dashboards.keystore" ] && [ -n "${WAZUH_INDEXER_KIBANASERVER_PASSWORD:-}" ]; then
  printf '%s' "${WAZUH_INDEXER_KIBANASERVER_PASSWORD}" |
    OSD_PATH_CONF="${config}" /usr/share/wazuh-dashboard/bin/opensearch-dashboards-keystore \
      add --allow-root -f --stdin opensearch.password >/dev/null
fi

exec /entrypoint.sh "$@"
