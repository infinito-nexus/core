#!/bin/sh
[ -n "$1" ] && [ -n "$2" ] || exit 64
case "$2" in
local) echo "cid-$1" ;;
worker) exit 64 ;;
down) exit 65 ;;
remote) exit 66 ;;
gone) exit 67 ;;
*) exit 2 ;;
esac
