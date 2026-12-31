#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-jitsi/tests/integration/python/test_pod_start.py
# Param: $1    service of the image that keeps the pod alive.
# Param: $2..  services of the image that run beside it.
set -euo pipefail

main="$1"
shift
export PATH="${0%/*}:${PATH}"

for script in /etc/cont-init.d/*; do
  [ "${script##*/}" = 01-set-timezone ] || bash "${script}"
done

if [ "${main}" = 50-prosody ] && [ "${AUTH_TYPE}" = ldap ]; then
  (umask 077 && tpl /defaults/saslauthd.conf >/run/saslauthd.conf)
  while kill -0 "$$"; do
    LDAPTLS_REQCERT=allow saslauthd -a ldap -O /run/saslauthd.conf -c -m /run/saslauthd -n 5 -d ||
      echo "saslauthd ended with $?" >&2
    sleep 1
  done &
fi

for service in "$@"; do
  bash "/etc/services.d/${service}/run" &
done
exec bash "/etc/services.d/${main}/run"
