#!/usr/bin/env bash
set -euo pipefail

: "${LDAP_HEALTHCHECK_REQUIRE_MEMBEROF:=false}"

port=389
if [ "${OPENLDAP_HA:-false}" = "true" ]; then
  port="${LDAP_PORT:?LDAP_PORT must be set in HA form}"
fi

ldapsearch -x -H "ldap://127.0.0.1:${port}" -s base -b "" "(objectClass=*)" dn >/dev/null 2>&1

if [ "${LDAP_HEALTHCHECK_REQUIRE_MEMBEROF}" = "true" ]; then
  ldapsearch -Q -Y EXTERNAL -H ldapi:/// -LLL \
    -b "cn=config" "(&(objectClass=olcOverlayConfig)(olcOverlay=memberof))" dn \
    | grep -q "^dn:"
fi
