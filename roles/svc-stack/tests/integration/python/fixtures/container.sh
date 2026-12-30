#!/bin/sh
echo "$*" >> "$STUB_CONTAINER_LOG"
printf '%s\n' "$STUB_TEST_STDERR" >&2
exit "$STUB_TEST_RC"
