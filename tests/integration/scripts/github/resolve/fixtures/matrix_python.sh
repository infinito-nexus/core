#!/usr/bin/env bash
set -euo pipefail

if [[ "${2}" != "cli.meta.ci.matrix" ]]; then
	exec "${REAL_PYTHON}" "$@"
fi
printf '%s\n' "${@:3}" >"${STUB_ARGUMENTS}"
printf '%s\n' "${STUB_BATCHES}"
