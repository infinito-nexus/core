#!/bin/sh
# Param $1: the Python program of files/python/kv_compare.py.
# Param $2: KV v2 mount of the key.
# Param $3: key below the mount.
# Param $4...: the command that runs files/shell/kv.sh in the OpenBao container.
# Param stdin: the AppRole login JSON, then the wanted fields as JSON, one line each.
set -eu
# shellcheck disable=SC3040
set -o pipefail
compare="$1"
mount="$2"
path="$3"
shift 3
IFS= read -r login || :  # nocheck: shell-or-true -- :? below judges an empty login
: "${login:?arrived empty on stdin}"
IFS= read -r data || :  # nocheck: shell-or-true -- :? below judges an empty data
: "${data:?arrived empty on stdin}"
{
  printf '%s\n' "$data"
  printf '%s\n' "$login" | "$@" read "$mount" "$path"
} | python3 -c "$compare"
