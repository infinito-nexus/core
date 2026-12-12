#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source "$1"
cache_pin_install_map "$2" "$3"
