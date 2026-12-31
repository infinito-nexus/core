#!/bin/sh
# Args: 1 the option that removes, 2 the program, whose capability is the file beside it.
set -eu
test "$1" = -r
exec rm "$2.capability"
