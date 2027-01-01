#!/bin/sh
# Param: $1 $2    - `exec` and the container id, whose command runs here instead
# Param: BUSY_PID - process that answers nobody for half a second while a FAILOVER starts
# Param: CALLS    - log that gets one line for each FAILOVER
shift 2
case " $* " in
  *" FAILOVER "*) ;;
  *) exec "$@" ;;
esac
kill -STOP "$BUSY_PID"
"$@"
code=$?
sleep 0.5
kill -CONT "$BUSY_PID"
echo FAILOVER >>"$CALLS"
exit "$code"
