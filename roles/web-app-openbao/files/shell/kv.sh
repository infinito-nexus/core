#!/bin/sh
# Param $1: read prints the key's JSON or nothing, write stores the data line, delete drops every version.
# Param $2: KV v2 mount of the key.
# Param $3: key below the mount.
# Param stdin: the AppRole login JSON, then for write the fields as JSON, one line each.
set -eu
IFS= read -r login || :  # nocheck: shell-or-true -- :? below judges an empty login
: "${login:?arrived empty on stdin}"
BAO_TOKEN="$(printf "%s" "$login" | bao write -field=token auth/approle/login -)"
export BAO_TOKEN
trap "bao token revoke -self >/dev/null 2>&1 || true" EXIT
case "$1" in
read)
  exec 3>&1
  err="$(bao kv get -format=json -mount="$2" "$3" 2>&1 >&3)" || case "$err" in
    *"No value found"*) ;;
    *)
      printf "%s\n" "$err" >&2
      exit 1
      ;;
  esac
  ;;
write)
  IFS= read -r data || :  # nocheck: shell-or-true -- :? below judges an empty data
  : "${data:?arrived empty on stdin}"
  printf "%s" "$data" | bao kv put -mount="$2" "$3" - >/dev/null
  ;;
delete)
  bao kv metadata delete -mount="$2" "$3" >/dev/null
  ;;
esac
