#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/sys-svc-container/tests/integration/python/files/test_container_kubernetes.py
# Args: $1 the name the messages carry, empty for a command that gets no input,
#       then the command.

_where=$1
shift
[ -n "$_where" ] || exec "$@" </dev/null
if ! command -v base64 >/dev/null || ! command -v sed >/dev/null; then
  echo "[container] $_where needs base64 and sed to take an input" >&2
  exit 126
fi
{
  {
    read -r _reader _rest </proc/self/stat
    echo "$_reader" >&3
    exec sed -n '/^\.$/q;p' 3>&-
  } | base64 -d 3>&-
} 3>&1 2>/dev/null | {
  read -r _reader
  : "${_reader:?the shell in the container names no reader}"
  (exec "$@")
  _code=$?
  {
    read -r _pid _name _rest <"/proc/$_reader/stat" &&
      [ "$_name" = "(sed)" ] &&
      kill "$_reader"
  } 2>/dev/null
  exit "$_code"
}
