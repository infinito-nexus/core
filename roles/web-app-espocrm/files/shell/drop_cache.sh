#!/usr/bin/env sh
# Param $1: cache directory EspoCRM fills again by itself.
set -eu

cache="${1:?cache directory is required}"
stale="$cache.stale"

rm -rf "$stale"
[ -d "$cache" ] || exit 0
mv -T "$cache" "$stale"
rm -rf "$stale"
