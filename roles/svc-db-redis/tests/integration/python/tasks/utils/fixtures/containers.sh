#!/bin/sh
# Param: $1         - `inspect` or `exec`
# Param: CONTAINERS - folder with one file for each container that runs, which exports its environment
# Param: CALLS      - log that gets the container id and the last two words of each command run in a container
if [ "$1" = inspect ]; then
  [ -f "$CONTAINERS/$4" ]
  exit
fi
shift
[ "$1" != -i ] || shift
id="$1"
shift
# shellcheck source=/dev/null
. "$CONTAINERS/$id" || exit 1
echo "$id $*" | awk '{ print $1, $(NF - 1), $NF }' >>"$CALLS"
exec "$@"
