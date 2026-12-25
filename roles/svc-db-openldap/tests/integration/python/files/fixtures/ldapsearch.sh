#!/usr/bin/env bash
# Param: STUB_SERVER   up or down
# Param: STUB_OVERLAY  overlay the configuration holds, empty for none
set -euo pipefail

if [[ "${STUB_SERVER:?}" == down ]]; then
	echo "ldap_sasl_bind(SIMPLE): Can't contact LDAP server (-1)" >&2
	exit 255
fi
case "$*" in
*"-H ldapi:///"*"(olcOverlay=${STUB_OVERLAY:-none})"*)
	printf 'dn: olcOverlay={0}%s,olcDatabase={1}mdb,cn=config\n\n%*s\n' "${STUB_OVERLAY}" 200000 ""
	;;
*"-H ldapi:///"*) ;;
*) printf 'dn:\n\n' ;;
esac
