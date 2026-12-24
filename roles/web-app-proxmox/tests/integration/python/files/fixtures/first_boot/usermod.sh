#!/bin/sh
# Param FAKE_ROOT: root folder of the guest.
set -eu
shadow="${FAKE_ROOT:?}/etc/shadow"
case "$1" in
-p) hash="$2" ;;
-L) hash="!$(cut -d: -f2 "$shadow")" ;;
esac
printf 'root:%s:19000:0:99999:7:::\n' "$hash" >"$shadow"
