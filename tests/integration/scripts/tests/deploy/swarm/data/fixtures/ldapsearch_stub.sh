#!/bin/sh
set -eu
case "$*" in
*"cn=marker-${STUB_MARKER}"[,\)]*) ;;
*) exit 0 ;;
esac
case "$*" in
*"(objectClass="*) [ "${STUB_INDEXED}" = true ] || exit 0 ;;
esac
echo "dn: cn=marker-${STUB_MARKER},ou=failover-check,dc=example,dc=org"
