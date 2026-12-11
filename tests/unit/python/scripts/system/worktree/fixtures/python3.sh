#!/bin/sh
printf "%s\n" "$@" >"$STUB_ARGV"
[ "$STUB_RELEASE_EXIT" = 0 ] || exit "$STUB_RELEASE_EXIT"
echo 'Slot 3 of stack feat released.'
