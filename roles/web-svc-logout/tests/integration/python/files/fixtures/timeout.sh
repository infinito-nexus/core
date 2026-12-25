#!/usr/bin/env bash
# Param: CALLS  file it creates when it is called
set -eu
touch "${CALLS:?}"
exit 124
