#!/bin/sh
# Param: STUB_ROOT - directory whose file `calls` gets every call that changes something
#
# Returns: 1 for a node name without its domain, which this swarm does not know
case "$1 $2" in
  "node ls")
    printf 'Leader\nReachable\nReachable\n'
    exit
    ;;
  "node inspect")
    format="$4"
    shift 4
    ;;
  *)
    echo "$*" >>"$STUB_ROOT/calls"
    for name in "$@"; do :; done
    set -- "$name"
    ;;
esac
for name in "$@"; do
  case "$name" in
    *.example.org) ;;
    *) exit 1 ;;
  esac
  case "$format" in
    *Labels*) printf '"%s": {}\n' "$name" ;;
    *Role*) echo worker ;;
  esac
done
