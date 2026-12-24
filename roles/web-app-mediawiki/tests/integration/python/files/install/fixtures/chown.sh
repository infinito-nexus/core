#!/bin/sh
# Param: $STUB_LOG  file every call is appended to
echo "chown $*" >>"$STUB_LOG"
