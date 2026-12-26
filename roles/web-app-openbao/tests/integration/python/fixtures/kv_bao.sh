#!/bin/sh
printf '%s|%s\n' "${BAO_TOKEN:-none}" "$*" >>"$FAKE_BAO_CALLS"
case "$1 $2" in
"write -field=token") printf 'stdin|%s\n' "$(cat)" >>"$FAKE_BAO_CALLS"; echo fake-token ;;
"token revoke") ;;
"kv get") case "$FAKE_KV" in
  held) echo '{"data": {"data": {"token_id": "t-1", "secret": "s-held-5c2e"}}}' ;;
  missing) echo "No value found at $5" >&2; exit 2 ;;
  sealed) echo "Error making API request. Code: 503. Errors: * Vault is sealed" >&2; exit 2 ;;
  denied) echo "Error making API request. Code: 403. Errors: * permission denied" >&2; exit 2 ;;
  esac ;;
"kv put") printf 'stdin|%s\n' "$(cat)" >>"$FAKE_BAO_CALLS" ;;
"kv metadata") ;;
*) exit 97 ;;
esac
