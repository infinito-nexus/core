#!/usr/bin/env bash
set -euo pipefail

if [ -d /var/wazuh-manager/queue/keystore ] && [ -n "${WAZUH_INDEXER_MANAGER_PASSWORD:-}" ]; then
  printf '%s' "${WAZUH_INDEXER_MANAGER_PASSWORD}" |
    /var/wazuh-manager/bin/wazuh-manager-keystore -f indexer -k password >/dev/null
fi

exec /entrypoint.sh "$@"
