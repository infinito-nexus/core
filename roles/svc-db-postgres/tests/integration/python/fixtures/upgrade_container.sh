#!/bin/sh
set -eu

printf '%s\n' "$*" >>"${STUB_ROOT}/calls"

case "$1" in
ps)
	pattern=""
	for arg in "$@"; do
		case "${arg}" in
		name=*) pattern="${arg#name=}" ;;
		esac
	done
	while read -r name id; do
		if printf '%s\n' "${name}" | grep -qE "${pattern}"; then
			printf '%s\n' "${id}"
		fi
	done <"${STUB_ROOT}/running"
	;;
exec)
	sql="$(cat)"
	database=""
	server=""
	for arg in "$@"; do
		case "${arg}" in
		PGDATABASE=*) database="${arg#PGDATABASE=}" ;;
		"$(sed -n 's/^postgres //p' "${STUB_ROOT}/running")") server="${arg}" ;;
		esac
	done
	if [ -z "${server}" ]; then
		echo "psql: not found" >&2
		exit 127
	fi
	case "${sql}" in
	*pg_extension*) cat "${STUB_ROOT}/extensions/${database}" ;;
	*pg_database*) ls "${STUB_ROOT}/extensions" ;;
	*) exit 64 ;;
	esac
	;;
run)
	case "$*" in
	*"--entrypoint find"*) cat "${STUB_ROOT}/controls" ;;
	esac
	;;
esac
