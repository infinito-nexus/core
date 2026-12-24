#!/usr/bin/env bash
# Args:
#   $1  the path of occ
#   $2  user:info or user:resetpassword
# Files in STUB_DIR:
#   info           what user:info prints
#   refusal        what user:resetpassword refuses with, when the file exists
#   password.USER  the password user:resetpassword stored
set -euo pipefail

case "$2" in
  user:info) cat "${STUB_DIR:?}/info" ;;
  user:resetpassword)
    if [[ -e "${STUB_DIR:?}/refusal" ]]; then
      cat "$STUB_DIR/refusal"
      exit 1
    fi
    printf '%s' "${OC_PASS:?}" >"$STUB_DIR/password.${*: -1}"
    ;;
  *) exit 64 ;;
esac
