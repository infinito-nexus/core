#!/bin/sh
# Args:
#   $1  the store AppRole
#   $2  the tenant mount
# Returns:
#   stdout: "<path> <value>", the one tenant secret the store wrote and erased again
set -eu

if [ "$#" -ne 2 ]; then
  echo "store-audit-probe.sh: expected <store role> <tenant mount>, got $# arguments" >&2
  exit 64
fi
role="$1"
mount="$2"
secret_accessor=""
token_accessor=""
path=""
erased=""

field() {
  printf '%s\n' "$2" | sed -n "s/^ *\"$1\": \"\([^\"]*\)\".*/\1/p"
}

unclean() {
  echo "store-audit-probe.sh: could not $1" >&2
  [ "$status" -ne 0 ] || status=1
}

cleanup() {
  status=$?
  if [ -n "$path" ] && [ -z "$erased" ] &&
    ! bao kv metadata delete -mount="$mount" "$path" </dev/null >/dev/null; then
    unclean "erase the probe key $mount/$path"
  fi
  if [ -n "$token_accessor" ] &&
    ! bao token revoke -accessor "$token_accessor" </dev/null >/dev/null; then
    unclean "revoke the store token"
  fi
  if [ -n "$secret_accessor" ] && [ -z "$token_accessor" ] &&
    ! bao write -f "auth/approle/role/$role/secret-id-accessor/destroy" \
      secret_id_accessor="$secret_accessor" </dev/null >/dev/null; then
    unclean "destroy the unused secret ID"
  fi
  exit "$status"
}
trap cleanup EXIT

minted=$(bao write -format=json -f "auth/approle/role/$role/secret-id" num_uses=1 ttl=5m </dev/null)
secret_accessor=$(field secret_id_accessor "$minted")
role_id=$(bao read -field=role_id "auth/approle/role/$role/role-id" </dev/null)
login=$(printf '{"role_id":"%s","secret_id":"%s"}' "$role_id" "$(field secret_id "$minted")" |
  bao write -format=json auth/approle/login -)
token_accessor=$(field accessor "$login")
token=$(field client_token "$login")
path="ws-audit-probe/$(date +%s)-$$"
value="store-audit-$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
BAO_TOKEN="$token" bao kv put -mount="$mount" "$path" value="$value" </dev/null >/dev/null
BAO_TOKEN="$token" bao kv metadata delete -mount="$mount" "$path" </dev/null >/dev/null
erased=1
printf '%s %s\n' "$path" "$value"
