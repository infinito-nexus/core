#!/bin/sh
# Param: $1 the exit status.
echo out
echo err >&2
exit "$1"
