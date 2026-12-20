#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source <(sed -n '/^largest_dirs() {$/,/^}$/p' "$1")
largest_dirs "$2"
