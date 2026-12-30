#!/bin/sh
# Param: FAKE_DIR - directory that keeps one line per round the caller waited; the caller gets a SIGTERM in the third
echo round >>"$FAKE_DIR/rounds"
[ "$(wc -l <"$FAKE_DIR/rounds")" -lt 3 ] || kill -TERM "$PPID"
