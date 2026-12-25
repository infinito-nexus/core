#!/bin/sh
# Param: $STUB_PASSWORDS  file the content of both password files is written to, one per line
while [ $# -gt 0 ]; do
	case "$1" in
	--dbpassfile | --passfile)
		cat "$2"
		echo
		;;
	esac
	shift
done >"$STUB_PASSWORDS"
