#!/bin/sh
# Param: $1 - data directory of the instance
# Param: $2 - mark of an instance that holds a full copy
# Param: $3 - mark of a diverged copy
# Param: $4 - mark of a creation or a copy in progress
# Returns: "empty", "ready" or "data"
set -eu

if [ -e "$3" ] || [ -e "$4" ] || [ ! -d "$1/mysql" ]; then
  echo empty
elif [ -e "$2" ]; then
  echo ready
else
  echo data
fi
