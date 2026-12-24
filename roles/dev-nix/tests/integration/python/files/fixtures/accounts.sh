#!/usr/bin/env bash
# Param: $0         the program it stands in for: getent, id, userdel or groupdel
# Param: STUB_ETC   directory with `passwd` and `group`
# Param: STUB_BUSY  the user userdel refuses because it still runs a process, empty for none
set -euo pipefail

name="${!#}"
case "${0##*/}" in
getent) file="$1" ;;
id | userdel) file="passwd" ;;
groupdel) file="group" ;;
esac

entry="$(grep "^${name}:" "${STUB_ETC:?}/${file}")" || exit 2

case "${0##*/}" in
getent) printf '%s\n' "${entry}" ;;
userdel)
	if [ "${name}" = "${STUB_BUSY?}" ]; then
		exit 8
	fi
	sed -i "/^${name}:/d" "${STUB_ETC}/${file}"
	;;
groupdel) sed -i "/^${name}:/d" "${STUB_ETC}/${file}" ;;
esac
