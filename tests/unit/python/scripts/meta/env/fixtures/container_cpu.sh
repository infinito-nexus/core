#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source "$1"
flags=()
container_cpu_env_flags flags
printf '%s\n' "${flags[@]}" "affinity=$(container_cpu_affinity)"
