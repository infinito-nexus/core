#!/bin/sh
# Param: $STUB_LOG  file the start of the image entrypoint is appended to
{
	printf 'start'
	printf ' <%s>' "$@"
	echo
} >>"$STUB_LOG"
