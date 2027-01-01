#!/bin/sh
# Param $1: KV v2 mount of the key.
# Param $2: key below the mount.
# Param $3...: the command that runs files/shell/kv.sh in the OpenBao container.
# Param stdin: the AppRole login JSON, then the wanted fields as JSON, one line each.
# Output stdout: what files/python/kv_compare.py reads; nothing when the read failed, which that program refuses.
set -eu
mount="$1"
path="$2"
shift 2
IFS= read -r login
: "${login:?arrived empty on stdin}"
IFS= read -r data
: "${data:?arrived empty on stdin}"
held="$(printf '%s\n' "$login" | "$@" read "$mount" "$path")"
printf '%s\n%s\n' "$data" "$held"
