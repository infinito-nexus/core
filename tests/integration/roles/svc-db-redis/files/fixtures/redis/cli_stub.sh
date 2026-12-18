#!/bin/sh
[ "$REDISCLI_AUTH" = "$STUB_EXPECTED_AUTH" ] || exit 1
while [ $# -gt 0 ]; do
  case "$1" in
    -h) host="$2"; shift 2 ;;
    *) shift ;;
  esac
done
[ -f "$FAKE_DIR/answers/$host" ] || exit 1
cat "$FAKE_DIR/answers/$host"
