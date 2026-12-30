#!/usr/bin/env bash
#   STUB_LOG  file that receives one line per call
set -euo pipefail

printf '%s\n' "$*" >>"${STUB_LOG:?}"
exit 1
