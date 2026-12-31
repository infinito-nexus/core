#!/usr/bin/env bash
set -euo pipefail

name="$(basename "$0")"
printf '%s [%s] %s\n' "${name}" "${WAZUH_APPS:-}" "$*" >>"${COMMAND_LOG}"
if [[ "${name} $*" == *"${COMMAND_FAILS}"* ]]; then
	exit 1
fi
