#!/usr/bin/env bash
set -euo pipefail
drill="$1"
start="$2"
set --
# shellcheck source=/dev/null
source <(tail -n "+${start}" "${drill}")
