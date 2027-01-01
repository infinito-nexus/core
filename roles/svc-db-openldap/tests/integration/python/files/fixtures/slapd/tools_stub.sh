#!/bin/sh
set -eu
case "$(basename "$0")" in
id) echo 100 ;;
slappasswd) cat >/dev/null ;;
ldapsearch) [ -s "${STUB_OPENED}" ] ;;
slapadd)
  case "$*" in
  "-n 0 "*) mkdir -p "${STUB_CONFIG}/cn=config" ;;
  *) cat >/dev/null && echo indexed >"${STUB_DATA}/data.mdb" ;;
  esac
  ;;
slapcat) [ "$(cat "${STUB_DATA}/data.mdb")" = "no entry" ] || echo "dn: ${LDAP_SUFFIX}" ;;
slapindex)
  [ "$*" = "-F ${STUB_CONFIG} -b ${LDAP_SUFFIX}" ]
  [ "$(cat "${STUB_DATA}/data.mdb")" != "no entry" ]
  [ -d "${STUB_CONFIG}/cn=config" ]
  echo indexed >"${STUB_DATA}/data.mdb"
  ;;
slapd) cat "${STUB_DATA}/data.mdb" >"${STUB_OPENED}" 2>/dev/null || echo empty >"${STUB_OPENED}" ;;
esac
