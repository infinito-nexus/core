#!/usr/bin/env bash
#   PACKAGE_LOG      file that receives one line per call
#   PACKAGE_BUILDER  name of the tool that builds the package
#   PACKAGE_RESULT   package file that the builder writes
set -euo pipefail

name="$(basename "$0")"
printf '%s %s\n' "${name}" "$*" >>"${PACKAGE_LOG:?}"
if [[ "${name}" == "${PACKAGE_BUILDER:?}" ]]; then
	mkdir -p "$(dirname "${PACKAGE_RESULT:?}")"
	touch "${PACKAGE_RESULT}"
fi
