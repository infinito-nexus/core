#!/usr/bin/env bash
# Param: $1  the shell script to parse
set -euo pipefail
eval "parsed() {
$(<"$1")
}"
declare -f parsed
