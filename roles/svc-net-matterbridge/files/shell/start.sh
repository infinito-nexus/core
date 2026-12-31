#!/bin/sh
# Param $1: configuration of the bridge.
# Param $2: awk program every line of the log runs through.
# Param $3 and on: addresses of the chats; the bridge starts once each answers.
# shellcheck disable=SC3040
set -eu -o pipefail

configuration=$1
log_filter=$2
shift 2

for address in "$@"; do
  # Exception: the bridge exits when a chat answers 502 at its start, right after its health check was green once.
  until wget -q -T 5 -O - "$address" >/dev/null; do
    echo "waiting for $address"
    sleep 2
  done
done

matterbridge -nocolor -conf "$configuration" 2>&1 | awk -f "$log_filter"
