#!/bin/sh
# Arguments:
#   $1  the folder
# Output: how many KiB its content takes
set -eu

du -skx "$1"
