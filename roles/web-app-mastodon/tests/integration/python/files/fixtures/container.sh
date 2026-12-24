#!/bin/sh
# Param: $STUB_LOG  file every argument of the call is written to, one per line
# Param: $STUB_RC   exit code of a command that runs below `timeout`; any other command ends with 0
printf '%s\n' "$@" >>"$STUB_LOG"
case " $* " in *" timeout $GARBAGE_COLLECTOR_APP_TIMEOUT "*) exit "$STUB_RC" ;; esac
