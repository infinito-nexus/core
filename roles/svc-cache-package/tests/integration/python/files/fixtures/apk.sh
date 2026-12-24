#!/usr/bin/env bash
# Param: STUB_PACKAGES  directory with the program a package installs, under the package's name
set -euo pipefail

[ "$1" = "add" ]
for package in "$@"; do
	if [ -e "${STUB_PACKAGES:?}/${package}" ]; then
		ln -s "${STUB_PACKAGES}/${package}" "${0%/*}/${package}"
	fi
done
