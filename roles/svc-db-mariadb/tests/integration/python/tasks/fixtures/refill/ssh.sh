#!/usr/bin/env bash
# Param: <own directory>/broken - exists once the connection to the host broke
# Param: last argument - the command to run on the host, which is this machine
set -euo pipefail

if [ -e "$(dirname "$0")/broken" ]; then
  echo "ssh: connect to host 127.0.0.1 port 22: Connection timed out" >&2
  exit 255
fi
exec sh -c "${*: -1}"
