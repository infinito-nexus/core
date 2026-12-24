#!/bin/sh
# Param: $STUB_LOG       file every wait is appended to
# Param: $STUB_ARRIVALS  colon-separated files of which every wait creates the next one
# Param: $STUB_PATIENCE  number of waits after which the waiting script is killed
echo wait >>"$STUB_LOG"
waits=$(wc -l <"$STUB_LOG")
arrival=$(printf '%s\n' "$STUB_ARRIVALS" | cut -d: -f"$waits")
[ -z "$arrival" ] || : >"$arrival"
[ "$waits" -lt "$STUB_PATIENCE" ] || kill "$PPID"
