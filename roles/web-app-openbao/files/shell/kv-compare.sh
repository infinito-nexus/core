#!/bin/sh
# Param $1: the Python program of files/python/kv_compare.py.
# Param $2: KV v2 mount of the key.
# Param $3: key below the mount.
# Param $4...: the command that runs files/shell/kv.sh in the OpenBao container.
# Param stdin: the AppRole login JSON, then the wanted fields as JSON, one line each.
set -eu
compare="$1"
mount="$2"
path="$3"
shift 3
IFS= read -r login
: "${login:?arrived empty on stdin}"
IFS= read -r data
: "${data:?arrived empty on stdin}"
held="$(printf '%s\n' "$login" | "$@" read "$mount" "$path")"
printf '%s\n%s\n' "$data" "$held" | python3 -c "$compare"
