#!/usr/bin/env bash
printf "%s\n" "$*" >>"${STUB_LOG}"
if [ "$1" = cat ] && [ "$2" = /sys/class/zram-control/hot_add ]; then echo 1; fi
if [ "$1" = zramctl ] && [ "$2" = --find ]; then exit 1; fi
