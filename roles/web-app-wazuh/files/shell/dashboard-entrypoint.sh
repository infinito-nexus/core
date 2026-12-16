#!/usr/bin/env bash
set -euo pipefail

: "${WAZUH_DASHBOARD_CONFIG_SOURCE:?WAZUH_DASHBOARD_CONFIG_SOURCE must name the mounted opensearch_dashboards.yml}"

# Exception: the image rewrites opensearch_dashboards.yml in place on every start and refuses a file that is not root's and group-readable, so the read-only mount is copied, not mounted at its final path.
install -o root -g wazuh-dashboard -m 0640 \
  "${WAZUH_DASHBOARD_CONFIG_SOURCE}" /usr/share/wazuh-dashboard/config/opensearch_dashboards.yml

if [ -f /usr/share/wazuh-dashboard/config/opensearch_dashboards.keystore ] && [ -n "${WAZUH_INDEXER_KIBANASERVER_PASSWORD:-}" ]; then
  printf '%s' "${WAZUH_INDEXER_KIBANASERVER_PASSWORD}" |
    OSD_PATH_CONF=/usr/share/wazuh-dashboard/config /usr/share/wazuh-dashboard/bin/opensearch-dashboards-keystore \
      add --allow-root -f --stdin opensearch.password >/dev/null
fi

exec /entrypoint.sh "$@"
