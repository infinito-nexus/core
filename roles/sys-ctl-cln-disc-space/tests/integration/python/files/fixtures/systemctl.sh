#!/usr/bin/env bash
# Param: STUB_UNITS (env) - space-separated units `systemctl cat` finds.
# Param: STUB_LOG (env) - file that receives one line per call other than `cat`.
# Param: STUB_FAILING (env) - start of the logged line of the calls that fail.
if [ "$1" = cat ]; then
	[[ " ${STUB_UNITS?} " == *" $2 "* ]]
	exit
fi
printf 'systemctl %s\n' "$*" >>"${STUB_LOG:?}"
[[ "systemctl $*" != "${STUB_FAILING:?}"* ]]
