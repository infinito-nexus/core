#!/bin/sh
# Param: $1 $2 - `exec` and the container id, whose command runs here instead
shift 2
exec "$@"
