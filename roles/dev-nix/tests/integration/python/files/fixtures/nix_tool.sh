#!/usr/bin/env bash
# Param: STUB_LOG       file that receives each call, name and arguments
# Param: STUB_REFUSALS  directory with `<call>`, the error a call prints before it exits 3
set -euo pipefail

call="${0##*/} $*"
printf '%s\n' "${call}" >>"${STUB_LOG:?}"

if [ -f "${STUB_REFUSALS:?}/${call}" ]; then
	cat "${STUB_REFUSALS}/${call}" >&2
	exit 3
fi
