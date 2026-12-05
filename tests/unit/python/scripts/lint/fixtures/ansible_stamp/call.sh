#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source "$1"
shift
"$@"
