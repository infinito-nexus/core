#!/usr/bin/env bash
# Param -keystore: text file with one "alias certificate" line per entry
set -eu
mode="$1"
shift
while [ "$#" -gt 0 ]; do
	case "$1" in
	-alias) alias="$2" ;;
	-file) file="$2" ;;
	-keystore) store="$2" ;;
	esac
	shift
done
case "${mode}" in
-list) grep -q "^${alias} " "${store}" ;;
-importcert) echo "${alias} $(cat "${file}")" >>"${store}" ;;
esac
