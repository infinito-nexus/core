#!/bin/sh
# Param: $0         link named like the program it stands in for: dpkg, groupadd, useradd or chown
# Param: $STUB_LOG  file every call is appended to
name=${0##*/}
echo "$name $*" >>"$STUB_LOG"
[ "$name" != dpkg ] || echo arm64
