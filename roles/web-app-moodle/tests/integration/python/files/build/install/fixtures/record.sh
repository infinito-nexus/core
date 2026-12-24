#!/bin/sh
# Param: $0         link named like the program it stands in for: composer, file or chown
# Param: $STUB_LOG  file every call is appended to
echo "${0##*/} $*" >>"$STUB_LOG"
