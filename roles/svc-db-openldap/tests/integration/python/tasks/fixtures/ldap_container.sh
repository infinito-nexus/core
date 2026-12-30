#!/bin/sh
set -eu

case "$*" in
*ldapsearch*"(mail=*)"*) cat "${STUB_ROOT}/mail_holders" ;;
*ldapsearch*) cat "${STUB_ROOT}/users" ;;
*ldapadd*) cat >>"${STUB_ROOT}/added.ldif" ;;
*ldapmodify*) cat >>"${STUB_ROOT}/modified.ldif" ;;
*ldappasswd*)
	cat >/dev/null
	printf '%s\n' "$*" >>"${STUB_ROOT}/passwords"
	;;
*)
	echo "ldap_container.sh: unexpected call: $*" >&2
	exit 64
	;;
esac
