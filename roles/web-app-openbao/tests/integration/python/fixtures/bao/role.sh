#!/bin/sh
# Env: BAO_ROLE_PATH  the only path this OpenBao knows
# Env: BAO_ROLE_FILE  the role it holds, no file while it holds none
# Env: BAO_REFUSES  the verb it refuses, none when empty
set -eu
verb="$1"
if [ "$verb" = "$BAO_REFUSES" ]; then
  echo "Code: 403. Errors: * permission denied" >&2
  exit 2
fi
case "$*" in
"read -format=json $BAO_ROLE_PATH")
  if [ ! -f "$BAO_ROLE_FILE" ]; then
    echo "No value found at $BAO_ROLE_PATH" >&2
    exit 2
  fi
  printf '{\n  "request_id": "%s",\n  "data": %s\n}\n' "$$" "$(cat "$BAO_ROLE_FILE")"
  ;;
"write $BAO_ROLE_PATH -") cat >"$BAO_ROLE_FILE" ;;
*) exit 98 ;;
esac
