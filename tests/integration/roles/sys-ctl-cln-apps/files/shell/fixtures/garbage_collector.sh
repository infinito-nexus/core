#!/bin/sh
app="${0%/*}"
app="${app##*/}"
printf '%s %s\n' "$1" "$GARBAGE_COLLECTOR_ADDRESS" >"$MARKER_DIR/$app"
printf '%s\n' "$GARBAGE_COLLECTOR_APP_TIMEOUT" >"$MARKER_DIR/$app.timeout"
sleep "${STUB_SLEEP:?}"
exit "${STUB_EXIT:?}"
