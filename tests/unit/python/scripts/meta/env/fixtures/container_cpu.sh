#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source "$1"
flags=()
container_cpu_env_flags flags
pin=()
container_cpu_pin pin
printf '%s\n' "${flags[@]}" "pin=${pin[*]}"
