#!/usr/bin/env bash
# Param: $1  the file holding undo_apply, interrupted, finish and the traps of monitoring.sh
# Param: $2  the work directory the run creates
# Param: $3  1 while the run holds apply writes no settle confirmed, else 0
# Param: $4  the signal the run ends with; empty ends it with a failing command
# Param: RECORD     the file each step is recorded in
# Param: FAIL       the monitor.py command that fails, none if empty
# Param: KEEP       the exit code of monitor.py keep
# Param: SIGNAL_AT  the monitor.py command that sends this shell a TERM, none if empty
set -euo pipefail

export SCRIPT=monitoring.sh UNDO_FAILED=4 TAKE_BACK=3 helpers=/x alias=ws-x MONITOR_HOST=target
export workdir="$2" applied="$3"
mkdir "${workdir}"
exec 4>&1 >"${workdir}/lines" 3>&1

python3() {
	local step="$2"
	if [ "$1" = -I ]; then step="$3"; fi
	echo "${step}" >>"${RECORD}"
	if [ "${step}" = "${SIGNAL_AT}" ]; then kill -TERM $$; fi
	if [ "${step}" = keep ]; then return "${KEEP}"; fi
	[ "${step}" != "${FAIL}" ]
}

push_prometheus() {
	echo push >>"${RECORD}"
}

# shellcheck source=/dev/null
source "$1"
if [ -n "$4" ]; then kill -"$4" $$; fi
false
