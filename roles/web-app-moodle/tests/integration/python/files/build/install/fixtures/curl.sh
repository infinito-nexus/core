#!/bin/sh
# Param: $STUB_ARCHIVE  file every URL answers with; the download fails while it is missing
while [ "$1" != -o ]; do
	shift
done
[ -f "$STUB_ARCHIVE" ] || exit 22
exec cp "$STUB_ARCHIVE" "$2"
