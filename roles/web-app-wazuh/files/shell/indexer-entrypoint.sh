#!/usr/bin/env bash
if [ -n "${CA_TRUST_CERT:-}" ] && [ -r "${CA_TRUST_CERT}" ]; then
  CACERTS="/usr/share/wazuh-indexer/jdk/lib/security/cacerts"
  ALIAS="${CA_TRUST_NAME:?CA_TRUST_NAME must accompany CA_TRUST_CERT}"
  KEYTOOL="/usr/share/wazuh-indexer/jdk/bin/keytool"
  if ! "$KEYTOOL" -list -keystore "$CACERTS" -storepass changeit -alias "$ALIAS" >/dev/null 2>&1; then
    "$KEYTOOL" -importcert -noprompt -alias "$ALIAS" -file "$CA_TRUST_CERT" -keystore "$CACERTS" -storepass changeit
  fi
fi

if [ -n "${WAZUH_MAIL_ACCOUNT:-}" ]; then
  set -euo pipefail
  MADE="$(mktemp -d)"
  export OPENSEARCH_PATH_CONF="$MADE"
  cp "${INSTALL_DIR}/config/jvm.options" "${INSTALL_DIR}/config/log4j2.properties" "$MADE"
  touch "${MADE}/opensearch.yml"
  KEYSTORE="${INSTALL_DIR}/bin/opensearch-keystore"
  SETTING="opensearch.notifications.core.email.${WAZUH_MAIL_ACCOUNT}"
  "$KEYSTORE" create
  printf '%s' "${WAZUH_MAIL_USERNAME:?}" | "$KEYSTORE" add --stdin "${SETTING}.username"
  printf '%s' "${WAZUH_MAIL_PASSWORD:?}" | "$KEYSTORE" add --stdin "${SETTING}.password"
  install -m 0640 -g "${GROUP:?}" "${MADE}/opensearch.keystore" "${INSTALL_DIR}/config/opensearch.keystore"
  rm -rf "$MADE"
  unset OPENSEARCH_PATH_CONF WAZUH_MAIL_USERNAME WAZUH_MAIL_PASSWORD
fi

exec /entrypoint.sh "$@"
