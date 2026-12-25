#!/bin/sh
[ "$1" = "--appimage-extract" ] || exit 64
start=$(grep -n -m1 '^__PAYLOAD__$' "$0" | cut -d: -f1)
name=$(sed -n "$((start + 1))p" "$0")
mkdir -p squashfs-root/usr/bin
tail -n +"$((start + 2))" "$0" >"squashfs-root/usr/bin/${name}"
chmod 0755 "squashfs-root/usr/bin/${name}"
exit 0
# shellcheck disable=SC2317
__PAYLOAD__
