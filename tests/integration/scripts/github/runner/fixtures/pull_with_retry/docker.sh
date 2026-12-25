#!/usr/bin/env bash
# Param STUB_FAILURES: how many first calls fail with STUB_ERROR on stderr.
# Param STUB_CALLS: file that gets one line per call, the arguments and for a sign-in the password.
set -euo pipefail

line="$*"
if [[ "$1" == login ]]; then
	line+=" password=$(cat)"
fi
printf '%s\n' "${line}" >>"${STUB_CALLS:?}"
if (($(wc -l <"${STUB_CALLS}") <= ${STUB_FAILURES:?})); then
	printf '%s\n' "${STUB_ERROR:?}" >&2
	exit 1
fi
echo "stub: $1 succeeded"
