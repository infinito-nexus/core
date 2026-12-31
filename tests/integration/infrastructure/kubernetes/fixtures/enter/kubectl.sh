#!/bin/sh
# Env: KUBECTL_LOG KUBECTL_ANSWERS
{
  printf '%s ' "$@" | tr '\n' ' '
  echo
} >>"$KUBECTL_LOG"
case "$1" in
get)
  [ "$4" != pods ] || exec cat "$KUBECTL_ANSWERS/pods.json"
  exec cat "$KUBECTL_ANSWERS/$4.json"
  ;;
exec) ;;
*) exit 0 ;;
esac
while [ "$1" != "--" ]; do
  case "$1" in
  deployment/*) POD_SERVICE=${1#*/} ;;
  esac
  shift
done
shift
POD_USER=$(cat "$KUBECTL_ANSWERS/$POD_SERVICE.user")
export POD_SERVICE POD_USER
wrapper=0
case "$3" in *"cannot switch to"*) wrapper=7 ;; esac
place=$((wrapper + 3))
program=
eval "program=\${$place-}"
case "$program" in *"needs base64 and sed"*) wrapper=$((wrapper + 5)) ;; esac
place=0
for word in "$@"; do
  shift
  place=$((place + 1))
  [ "$place" -le "$wrapper" ] || continue
  [ "$place" != 6 ] || word=
  set -- "$@" "$word"
done
exec "$@" reached
