#!/bin/sh
# Param: $1 the column to print, always the usage in percent.
# Param: $2.. paths whose filesystem is asked for; without one, every filesystem of the host.
# Param: STUB_USAGE directory with one file per filesystem, named like the last part of its path, holding its usage.
set -eu

shift
echo "Use%"
if [ "$#" -eq 0 ]; then
	cat "${STUB_USAGE}"/*
	exit
fi
for path; do
	cat "${STUB_USAGE}/${path##*/}"
done
