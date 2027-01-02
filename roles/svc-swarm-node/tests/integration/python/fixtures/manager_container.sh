#!/bin/sh
# Param: STUB_ROOT  the directory of the run: every call is added to the file calls, the file heartbeat holds the seconds of the swarm
echo "$*" >>"${STUB_ROOT}/calls"
seconds="$(cat "${STUB_ROOT}/heartbeat")"
case "$*" in
*LocalNodeState*) echo active ;;
*NodeAddr*) echo 10.0.0.1:2377 ;;
*'HeartbeatPeriod.Nanoseconds}}') echo "${seconds}000000000" ;;
*'HeartbeatPeriod}}') echo "${seconds}s" ;;
"swarm update --dispatcher-heartbeat "*)
	period="${4%s}"
	echo "${period}" >"${STUB_ROOT}/heartbeat"
	;;
"swarm join-token "*) echo token ;;
*) exit 2 ;;
esac
