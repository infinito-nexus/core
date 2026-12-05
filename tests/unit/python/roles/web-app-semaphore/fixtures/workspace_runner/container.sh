#!/bin/sh
if [ "$1 $2" = "image ls" ]; then
  [ "$FAILING" = ls ] && exit 1
  exec cat "$LISTED"
fi
[ "$FAILING" = rm ] && exit 1
shift 2
printf '%s\n' "$@" >> "$REMOVED"
