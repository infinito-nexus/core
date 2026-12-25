#!/usr/bin/env bash
# Args:
#   as python3  -c <code>, which the real interpreter runs unrecorded, or
#               [-I] <helper>, then the arguments of the helper
#   otherwise   the arguments of the program it is linked as
# Env:
#   TASK_LOG        file that gets one JSON object per call: name, argv, environment
#   TASK_PYTHON     the real interpreter
#   TASK_STAND_INS  folder of bash scripts, each named like the helper or program it stands in for
# Exit: that of the stand-in, 0 without one
set -euo pipefail

name="${0##*/}"
if [ "${name}" = python3 ]; then
	if [ "$1" = -c ]; then
		exec "${TASK_PYTHON:?}" "$@"
	fi
	if [ "$1" = -I ]; then
		shift
		cat >/dev/null
	fi
	name="${1##*/}"
	shift
fi
jq -nc --arg name "${name}" '{name: $name, argv: $ARGS.positional, environment: $ENV}' \
	--args -- "$@" >>"${TASK_LOG:?}"
stand_in="${TASK_STAND_INS:?}/${name}"
if [ -f "${stand_in}" ]; then
	exec bash "${stand_in}" "$@"
fi
