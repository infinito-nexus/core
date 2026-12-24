#!/usr/bin/env bash
printf '%s\n' "$*" >> "$STUB_CALLS/${0##*/}"
case "$1" in
	-n) [ "$STUB_CHAIN" = "yes" ] ;;
	-C) [ "$STUB_PRESENT" = "yes" ] ;;
	*) exit 0 ;;
esac
