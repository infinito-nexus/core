#!/bin/sh
printf "qemu-img %s\n" "$*" >> "$FAKE_LOG"; case "$1" in create) : > "$5";; info) printf '{"actual-size": 4294967296}\n';; esac
