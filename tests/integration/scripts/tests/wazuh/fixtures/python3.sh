#!/usr/bin/env bash
# Param:
#   FAKE_PROOF  what the proof ends with
#   FAKE_CALLS  a file that gets every call
set -euo pipefail

printf 'python3 %s\n' "$*" >>"${FAKE_CALLS}"
if [[ "$3" == prove ]]; then
	exit "${FAKE_PROOF}"
fi
