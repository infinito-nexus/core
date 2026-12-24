#!/usr/bin/env bash
# Param: $0            the program it stands in for: chown, slappasswd, slaptest, slapadd or slapd
# Param: STUB_CALLS    folder that gets one file per program with its arguments
# Param: STUB_DATA     folder of the database
# Param: STUB_FAILING  program that leaves nothing behind
set -euo pipefail

program="${0##*/}"
printf '%s\n' "$@" >"${STUB_CALLS:?}/${program}"

case "${program}" in
slappasswd)
	cat >"${STUB_CALLS}/stdin of slappasswd"
	echo "{SSHA}hash"
	;;
slaptest)
	if [[ "${STUB_FAILING}" != slaptest ]]; then
		mkdir -p "$4/cn=config"
		cp "$2" "$4/cn=config/converted"
	fi
	missing_database=1
	exit "${missing_database}"
	;;
slapadd)
	content="$(cat)"
	[[ "${STUB_FAILING}" == slapadd ]] || echo "${content}" >"${STUB_DATA:?}/data.mdb"
	;;
esac
