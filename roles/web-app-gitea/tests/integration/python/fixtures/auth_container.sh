#!/bin/sh
printf '%s\n' "$@" >"$RECORD_DIR/container_argv"
shift
while [ $# -gt 0 ]; do
  case "$1" in
    -i) shift ;;
    -e|--user) shift 2 ;;
    *) break ;;
  esac
done
shift
if [ "$1" = sh ] && [ "$2" = -lc ]; then
  exec sh -c "$3"
fi
exec "$@"
