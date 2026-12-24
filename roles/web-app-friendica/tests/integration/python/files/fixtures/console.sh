#!/bin/sh
# Param: $STUB_LOG      file every change of an addon is appended to
# Param: $STUB_ADDONS   file with one enabled addon per line
# Param: $STUB_IGNORED  change the console confirms without doing it
[ "$2" != list ] || exec awk '{ rows = rows "| " $0 " |\n" } END { printf "%s", rows }' "$STUB_ADDONS"
echo "$2 $3" >>"$STUB_LOG"
[ "$2" != "$STUB_IGNORED" ] || exit 0
grep -vxF "$3" "$STUB_ADDONS" >"$STUB_ADDONS.new"
[ "$2" = disable ] || echo "$3" >>"$STUB_ADDONS.new"
mv "$STUB_ADDONS.new" "$STUB_ADDONS"
