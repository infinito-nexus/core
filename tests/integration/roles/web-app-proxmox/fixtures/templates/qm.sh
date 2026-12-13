#!/bin/sh
printf "qm %s\n" "$*" >> "$FAKE_LOG"
if [ "$1" = config ] && [ -f "$FAKE_CONFIGS/$2" ]; then cat "$FAKE_CONFIGS/$2"; exit 0; fi
[ "$1" = config ] && exit 2
exit 0
