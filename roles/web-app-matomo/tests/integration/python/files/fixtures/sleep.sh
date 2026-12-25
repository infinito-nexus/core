#!/bin/sh
# Param: $STUB_DIR  holds `next.log`, which the service writes during the first wait, and the log `calls`
echo wait >>"$STUB_DIR/calls"
[ ! -f "$STUB_DIR/next.log" ] || exec mv "$STUB_DIR/next.log" "$STUB_DIR/run.log"
