#!/bin/sh
printf '%s %s\n' "$HOSTMARK" "$*" >> "$STUB_CONTAINER_LOG"
case "$*" in
  *openresty*)
    if [ -n "$STUB_RELOAD_STDERR" ]; then
      printf '%s\n' "$STUB_RELOAD_STDERR" >&2
      exit 1
    fi
    ;;
esac
