#!/bin/sh
# Param: $1 - what it says
# Param: $2 - what it says next
next="$2"
said="$(printf '%s' "$1")"
echo "$said then $next"
