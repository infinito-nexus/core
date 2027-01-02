#!/usr/bin/env bash
set -euo pipefail

MANAGER_CONF=/etc/wazuh-manager/wazuh-manager.conf

if [ -d /var/wazuh-manager/queue/keystore ] && [ -n "${WAZUH_INDEXER_MANAGER_PASSWORD:-}" ]; then
  printf '%s' "${WAZUH_INDEXER_MANAGER_PASSWORD}" |
    /var/wazuh-manager/bin/wazuh-manager-keystore -f indexer -k password >/dev/null
fi

if grep -qs '<dual_stack>yes</dual_stack>' "${MANAGER_CONF}"; then
  sed -i -e '\|<dual_stack>yes</dual_stack>|d' -e '\|<ipv6>yes</ipv6>|d' "${MANAGER_CONF}"
fi

if [ "${WAZUH_MANAGER_DUAL_STACK:-}" = "yes" ]; then
  sed -i \
    -e '/<https>/a <dual_stack>yes</dual_stack>' \
    -e '/<legacy>/a <ipv6>yes</ipv6>' \
    -e '/<auth>/a <ipv6>yes</ipv6>' \
    "${MANAGER_CONF}"
fi

exec /entrypoint.sh "$@"
