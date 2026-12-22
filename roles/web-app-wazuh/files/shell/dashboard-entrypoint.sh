#!/usr/bin/env bash
set -euo pipefail

: "${WAZUH_DASHBOARD_CONFIG_SOURCE:?WAZUH_DASHBOARD_CONFIG_SOURCE must name the mounted opensearch_dashboards.yml}"
: "${WAZUH_DASHBOARD_ROOT_CA:?WAZUH_DASHBOARD_ROOT_CA must name the mounted root-ca.pem}"
: "${WAZUH_DASHBOARD_CERT_SOURCE:?WAZUH_DASHBOARD_CERT_SOURCE must name the mounted dashboard certificate}"
: "${WAZUH_DASHBOARD_KEY_SOURCE:?WAZUH_DASHBOARD_KEY_SOURCE must name the mounted dashboard key}"
: "${WAZUH_INDEXER_KIBANASERVER_PASSWORD:?WAZUH_INDEXER_KIBANASERVER_PASSWORD must hold the indexer password of kibanaserver}"
: "${WAZUH_MANAGER_WUI_PASSWORD:?WAZUH_MANAGER_WUI_PASSWORD must hold the Server API password of the dashboard user}"

config=/usr/share/wazuh-dashboard/config

place() {
  install -o root -g wazuh-dashboard -m 0640 "$1" "${config}/$2"
}

refresh_stored_password() {
  printf '%s' "$2" |
    OSD_PATH_CONF="${config}" /usr/share/wazuh-dashboard/bin/opensearch-dashboards-keystore \
      add --allow-root -f --stdin "$1" >/dev/null
}

# Exception: the image rewrites opensearch_dashboards.yml in place on every start and refuses a file that is not root's and group-readable, so the read-only mount is copied, not mounted at its final path.
place "${WAZUH_DASHBOARD_CONFIG_SOURCE}" opensearch_dashboards.yml
install -d -o root -g wazuh-dashboard -m 0750 "${config}/certs"
place "${WAZUH_DASHBOARD_ROOT_CA}" certs/indexer-ca.pem
place "${WAZUH_DASHBOARD_ROOT_CA}" certs/manager-ca.pem
place "${WAZUH_DASHBOARD_CERT_SOURCE}" certs/dashboard.pem
place "${WAZUH_DASHBOARD_KEY_SOURCE}" certs/dashboard-key.pem

if [ -f "${config}/opensearch_dashboards.keystore" ]; then
  refresh_stored_password opensearch.password "${WAZUH_INDEXER_KIBANASERVER_PASSWORD}"
  refresh_stored_password wazuh_core.hosts.default.password "${WAZUH_MANAGER_WUI_PASSWORD}"
fi

exec /entrypoint.sh "$@"
