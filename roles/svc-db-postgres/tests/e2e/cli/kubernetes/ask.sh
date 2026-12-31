#!/bin/sh
# Param: $1    what the command reads
# Param: $2... the command
set -eu

given="$1"
shift
printf '%s\n' "${given}" | "$@"
