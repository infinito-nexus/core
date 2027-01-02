#!/bin/sh
set -eu

if [ "$#" -ne 7 ]; then
  echo "write-raft-snapshot.sh: expected <backups-root> <machine-id-file> <application-id> <container-id> <workspace> <keep> <mark>, got $# arguments" >&2
  exit 64
fi
root="$1"
machine_id_file="$2"
application_id="$3"
cid="$4"
workspace="$5"
keep="$6"
mark="$7"

umask 077
hash=$(sha256sum "$machine_id_file")
hash=${hash%% *}
[ "${#hash}" -eq 64 ] || exit 1
app="$root/$hash/$application_id"
version="$app/$(date -u +%Y%m%d%H%M%S)-$$"
mkdir -p "$version"
final="$version/ws-$workspace.snap"
part="$final.part"
# shellcheck disable=SC2016
# nocheck: container-exec-resolver  runtime-resolved CID, delegated to the hosting node
container exec "$cid" \
  sh -c 'f=$(mktemp) && bao operator raft snapshot save "$f" >/dev/null && cat "$f"; rc=$?; rm -f "$f"; exit $rc' \
  > "$part" || { rm -rf "$version"; exit 1; }
[ -s "$part" ] || { rm -rf "$version"; exit 1; }
mv "$part" "$final"
: >"$version/$mark"
find "$app" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*' | sort -r | tail -n +"$((keep + 1))" | xargs -r rm -rf --
date +%s
