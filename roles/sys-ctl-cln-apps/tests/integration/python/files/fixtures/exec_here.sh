#!/bin/sh
[ "$1" = exec ] && [ "$2" = app ] && [ "$3" = timeout ] || exit 2
if [ -n "$FAKE_EXEC_FAIL" ]; then
  echo "container is not running" >&2
  exit 1
fi
shift 2
exec "$@"
