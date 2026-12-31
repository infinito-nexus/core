#!/usr/bin/env bash
set -euo pipefail
calls="$SEEN/$(tr -c '[:alnum:]\n' _ <<<"${*: -1}")"
echo refused >>"$calls"
[ "$(wc -l <"$calls")" -gt "$REFUSALS" ]
