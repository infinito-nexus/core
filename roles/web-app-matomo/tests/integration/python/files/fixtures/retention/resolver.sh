#!/bin/sh
# Environment:
#   STUB_SERVICE   stack and service key, with a space between, of the one swarm service that runs
#   STUB_RESOLVED  exit code of the resolver; only 0 prints the container id
[ "$1 $2" = "${STUB_SERVICE:-}" ] || exit 65
[ "${STUB_RESOLVED:-0}" = 0 ] || exit "${STUB_RESOLVED}"
echo 0123456789ab
