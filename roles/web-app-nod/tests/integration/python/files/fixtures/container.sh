#!/bin/sh
printf '%s\n' "$*" >>"${CALLS_FILE:?}"
cat >/dev/null
case "$*" in
*"${REFUSED:?}"*) exit 1 ;;
esac
