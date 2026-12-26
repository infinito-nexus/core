#!/bin/sh
echo "$*" >>"$FAKE_BAO_CALLS"
if [ "$1 $2" = "$FAKE_BAO_REFUSES" ]; then
  echo "bao refuses $1 $2" >&2
  exit 2
fi
used="${BAO_TOKEN:-$(cat "$HOME/.vault-token" 2>/dev/null)}"
case "$1 $2" in
"token create") printf %s "$FAKE_BAO_SHORT_LOGIN" ;;
"token revoke") echo "$used" >>"$FAKE_BAO_REVOKED" ;;
*) echo "$used" >>"$FAKE_BAO_USED" ;;
esac
