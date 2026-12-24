#!/usr/bin/env bash
# Param: -keystore  text file with one `<alias> <first line of the certificate>` per entry
# Param: STUB_LOG   file that receives the path each call was started under
set -euo pipefail

printf '%s\n' "$0" >>"${STUB_LOG:?}"

mode="$1"
while [ "$#" -gt 0 ]; do
	case "$1" in
	-alias) alias="$2" ;;
	-file) file="$2" ;;
	-keystore) store="$2" ;;
	esac
	shift
done

case "${mode}" in
-importcert)
	if [ ! -s "${file}" ] || grep -q "^${alias} " "${store}"; then
		exit 1
	fi
	printf '%s %s\n' "${alias}" "$(head -n 1 "${file}")" >>"${store}"
	;;
-list) grep "^${alias} " "${store}" ;;
*) exit 2 ;;
esac
