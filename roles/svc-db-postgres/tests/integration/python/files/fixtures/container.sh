#!/usr/bin/env bash
# Param: STUB_ENGINE  folder of the fake engine: `name` holds its container name, `container.log` gets every call
set -euo pipefail

printf '%q ' "$@" >>"${STUB_ENGINE:?}/container.log"
echo >>"${STUB_ENGINE}/container.log"

[[ "$1" == "exec" ]]
shift
variables=()
while [[ "$1" == -* ]]; do
	if [[ "$2" == *=* ]]; then
		variables+=("$2")
	else
		variables+=("$2=${!2}")
	fi
	shift 2
done
[[ "$1" == "$(<"${STUB_ENGINE}/name")" ]] || exit 125
shift

if [[ "${2:-}" == "-lc" ]]; then
	set -- "$1" -c "${@:3}"
fi
exec env -i "PATH=${PATH}" "STUB_ENGINE=${STUB_ENGINE}" "${variables[@]}" "$@"
