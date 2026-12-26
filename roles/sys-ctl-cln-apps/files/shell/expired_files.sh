#!/bin/bash
# @param $1 mode: routine | pressure, both use the same age
#
# Required environment:
#   GARBAGE_COLLECTOR_ADDRESS      container address, resolved by the sys-ctl-cln-apps dispatcher
#   GARBAGE_COLLECTOR_APP_TIMEOUT  seconds each in-container find may run, set by the dispatcher
#   GARBAGE_COLLECTOR_DAYS         days since the last write after which a file is removed
#   GARBAGE_COLLECTOR_PATHS        absolute paths, separated by spaces; only the file name may hold wildcards
set -euo pipefail

case "${1:-}" in
routine | pressure) ;;
*)
	echo "usage: $0 routine|pressure" >&2
	exit 64
	;;
esac

[[ ${GARBAGE_COLLECTOR_DAYS:?} =~ ^[1-9][0-9]*$ ]] || {
	echo "the age must be a whole number of days, at least 1, got '${GARBAGE_COLLECTOR_DAYS}'" >&2
	exit 64
}
read -ra paths <<<"${GARBAGE_COLLECTOR_PATHS:?}"
named_file='^/[^*?[]+/[^/]*[[:alnum:]][^/]*$'
for path in "${paths[@]}"; do
	[[ ${path} =~ ${named_file} ]] || {
		echo "not an absolute path with a named file: '${path}'" >&2
		exit 64
	}
done

in_container() {
	container exec "${GARBAGE_COLLECTOR_ADDRESS:?}" timeout "${GARBAGE_COLLECTOR_APP_TIMEOUT:?}" "$@"
}

in_container true
for path in "${paths[@]}"; do
	in_container test -d "${path%/*}" || continue
	in_container find "${path%/*}" -maxdepth 1 -type f -name "${path##*/}" \
		-mmin "+$((GARBAGE_COLLECTOR_DAYS * 1440))" -print -delete
done
