#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
shift
while [ "$#" -gt 0 ]; do
  case "$1" in
    -e|-u|-w) shift 2 ;;
    -*) shift ;;
    *) shift; break ;;
  esac
done
if [ "$1" = sh ]; then
  shift
  set -- bash "$@"
fi
exec "$@"
