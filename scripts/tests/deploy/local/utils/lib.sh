#!/usr/bin/env bash
set -euo pipefail

# Shared helpers for local deploy test scripts.

normalize_bool() {
	case "${1:-}" in
	true | True | TRUE | 1) printf '%s\n' "true" ;;
	false | False | FALSE | 0 | "") printf '%s\n' "false" ;;
	*)
		return 1
		;;
	esac
}

normalize_bool_or_default() {
	local value="${1:-}"
	local default="${2:?default boolean value is required}"
	local label="${3:-value}"
	local normalized

	if [[ -z "${value}" ]]; then
		printf '%s\n' "${default}"
		return 0
	fi

	if normalized="$(normalize_bool "${value}")"; then
		printf '%s\n' "${normalized}"
	else
		echo "WARN: ignoring invalid ${label} value '${value}', using default ${default}" >&2
		printf '%s\n' "${default}"
	fi
}

# Param PYTHON: interpreter that merges the JSON objects (required)
# Param INFINITO_INVENTORY_EXTRA_VARS: optional JSON object laid over the dev inventory vars
# Returns: the `init --vars` JSON object on stdout, the names of the extra vars on stderr
inventory_vars() {
	local base='{"RUNTIME": "dev"}'
	if [[ -z "${INFINITO_INVENTORY_EXTRA_VARS:-}" ]]; then
		printf '%s\n' "${base}"
		return 0
	fi
	"${PYTHON:?PYTHON must name the interpreter}" -c \
		'import json, sys; base, extra = map(json.loads, sys.argv[1:]); print(">>> Inventory extra vars merged:", ", ".join(sorted(extra)), file=sys.stderr); print(json.dumps({**base, **extra}))' \
		"${base}" "${INFINITO_INVENTORY_EXTRA_VARS}"
}
