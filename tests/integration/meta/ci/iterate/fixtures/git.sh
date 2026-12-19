#!/usr/bin/env bash
case "$1" in
fetch) exit 0 ;;
merge-base) printf '%s\n' "$STUB_BASE" ;;
diff) cat "$STUB_PATHS" ;;
*) exec "$STUB_GIT" "$@" ;;
esac
