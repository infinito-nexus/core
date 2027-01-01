#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/test_keep_result.py
# Arguments:
#   $1  the folder that keeps results
#   $2  the name of the one that keep_result.sh keeps
# Output:
#   "absent" when no such program began here, "running" as long as it runs, "lost"
#   when it is gone without a result. Otherwise the code it ended with, and from the
#   second line on what it printed, or what it said when the code is not 0
set -eu

result="$1/infinito-result-$2" state=lost

if [ ! -d "${result}" ]; then
    echo absent
    exit
fi
if grep -q -- "$2" "/proc/$(cat "${result}/process")/cmdline" 2>/dev/null; then
    state=running
fi
if [ ! -f "${result}/code" ]; then
    echo "${state}"
elif [ "$(cat "${result}/code")" = 0 ]; then
    cat "${result}/code" "${result}/printed"
else
    cat "${result}/code" "${result}/said"
fi
