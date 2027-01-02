#!/bin/sh
# Param: STUB_UP_SECONDS  how long the start waits until the application's own database is healthy
[ "$1 $2" = "up -d" ] || exit 2
sleep "${STUB_UP_SECONDS}"
