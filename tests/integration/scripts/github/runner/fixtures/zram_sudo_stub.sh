#!/usr/bin/env bash
printf "%s\n" "$*" >>"${STUB_LOG}"
if [ "$1" = zramctl ] && [ "$2" = --find ]; then echo /dev/zram0; fi
