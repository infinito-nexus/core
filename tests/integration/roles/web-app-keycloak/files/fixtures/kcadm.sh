#!/bin/sh
printf '%s\n' "$*" >> "$STUB_LOG/argv"
case "$1 $2" in
  "get users") printf 'id\n%s\n' "$STUB_USER_ID" ;;
  "update users/$STUB_USER_ID/reset-password") cat > "$STUB_LOG/credential" ;;
esac
