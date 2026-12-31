#!/usr/bin/env bash
set -euo pipefail

if [[ "$1" == "api" ]]; then
	if [[ " $* " == *" --paginate "* ]]; then
		cat "${ARTIFACTS}"
	else
		head -n 1 "${ARTIFACTS}"
	fi
	exit 0
fi
[[ "$1 $2" == "run download" ]]
run="$3"
while [[ "$1" != "--dir" ]]; do
	shift
done
printf '{"run": %s}' "${run}" >"$2/ledger.json"
