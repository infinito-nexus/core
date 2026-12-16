#!/usr/bin/env bash
set -euo pipefail

: "${WAZUH_DASHBOARD_CONFIG_SOURCE:?WAZUH_DASHBOARD_CONFIG_SOURCE must name the mounted opensearch_dashboards.yml}"

# Exception: the image rewrites opensearch_dashboards.yml in place on every start and refuses a file that is not root's and group-readable, so the read-only mount is copied, not mounted at its final path.
install -o root -g wazuh-dashboard -m 0640 \
  "${WAZUH_DASHBOARD_CONFIG_SOURCE}" /usr/share/wazuh-dashboard/config/opensearch_dashboards.yml

exec /entrypoint.sh "$@"
