#!/usr/bin/env bash
# Arguments:
#   $@        the arguments of one `hf` call, appended as one line to ${HF_CALLS}
# Environment:
#   HF_CALLS  file that records every call
#   HF_FAILS  number of leading calls that fail
# Output:
#   exit 1 for the first ${HF_FAILS} calls, exit 0 afterwards
set -euo pipefail
echo "$*" >>"${HF_CALLS}"
calls="$(wc -l <"${HF_CALLS}")"
[ "${calls}" -gt "${HF_FAILS}" ]
