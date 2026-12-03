#!/usr/bin/env sh
# Param $1: absolute path of the theme file inside the Gitea container.
# Output: CHANGED when the file was removed.
set -eu

target="${1:?theme file path is required}"

[ -e "$target" ] || exit 0
rm -f "$target"
echo CHANGED
