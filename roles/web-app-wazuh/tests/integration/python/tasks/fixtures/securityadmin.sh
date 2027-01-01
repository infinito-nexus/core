#!/usr/bin/env bash
# Param FAKE_ANSWERS: file with the exit code and the words of each answer to come, one per line; the last one stays
set -euo pipefail

mapfile -t answers <"${FAKE_ANSWERS:?}"
if [ "${#answers[@]}" -gt 1 ]; then
	printf '%s\n' "${answers[@]:1}" >"${FAKE_ANSWERS}"
fi
echo "${answers[0]#* }"
exit "${answers[0]%% *}"
