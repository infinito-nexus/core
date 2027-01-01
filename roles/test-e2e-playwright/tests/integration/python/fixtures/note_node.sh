#!/bin/sh
# Param: $1  the verb to note
# Env: STUB_NODE  the server, STUB_ROOT  the folder of the file calls
set -eu

echo "$1 ${STUB_NODE}" >>"${STUB_ROOT}/calls"
