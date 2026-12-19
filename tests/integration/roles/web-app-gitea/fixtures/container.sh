#!/bin/sh
[ "$1" = exec ] && [ "$2" = -u ] || exit 2
if [ -n "$FAKE_EXEC_FAIL" ]; then
  echo "container is not running" >&2
  exit 1
fi
shift 4
for arg do
  shift
  [ "$arg" = "$FAKE_CONTAINER_ROOT" ] && arg="$FAKE_ROOT"
  set -- "$@" "$arg"
done
exec "$@"
