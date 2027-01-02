#!/bin/sh
# Args:
#   $1      the path of a jwt role
#   stdin   the role as JSON
#   stdout  OPENBAO_CHANGED when OpenBao held another role before, or none
set -eu

path="$1"

held() {
  bao read -format=json "$path" | grep -v request_id
}

if ! before=$(held); then
  before=""
fi
bao write "$path" - >/dev/null
after=$(held)
[ "$before" = "$after" ] || echo OPENBAO_CHANGED
