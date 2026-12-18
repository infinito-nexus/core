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
# Returns: the `init --vars` JSON object on stdout
inventory_vars() {
	local base='{"ASYNC_ENABLED": false, "RUNTIME": "dev"}'
	if [[ -z "${INFINITO_INVENTORY_EXTRA_VARS:-}" ]]; then
		printf '%s\n' "${base}"
		return 0
	fi
	echo ">>> Inventory extra vars merged: ${INFINITO_INVENTORY_EXTRA_VARS}" >&2
	"${PYTHON:?PYTHON must name the interpreter}" -c \
		'import json, sys; base = json.loads(sys.argv[1]); base.update(json.loads(sys.argv[2])); print(json.dumps(base))' \
		"${base}" "${INFINITO_INVENTORY_EXTRA_VARS}"
}
