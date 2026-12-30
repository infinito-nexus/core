#!/bin/sh
cat >/dev/null
if [ ! -e "$STUB_DIR/up" ] || [ "$3" != "$STUB_TARGET" ]; then
  echo "Error response from daemon: No such container: $3" >&2
  exit 1
fi
shift $(($# - 3))
echo "$1 $2 $3" >> "$STUB_DIR/calls"
