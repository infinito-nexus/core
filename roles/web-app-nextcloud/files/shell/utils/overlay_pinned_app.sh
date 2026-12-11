#!/bin/sh
set -eu

# Usage:
#   overlay_pinned_app.sh <apps_directory> <app_id> <base_version> < <overlay.tar>
#   stdin: an uncompressed tar of the overlay files, paths relative to the app root.
#
# Exit: 0, with one "[CHANGED] <path>" line on stdout per overlay file that
# differed from the installed one and now replaces it; 3, with
# "[VERSION] <found>" on stderr and <apps_directory>/<app_id> left untouched,
# when its appinfo/info.xml names another version than <base_version>;
# non-zero on any other failure.

apps_dir="$1"
app_id="$2"
base_version="$3"
live="$apps_dir/$app_id"
stage="$apps_dir/.$app_id.overlay"

found="$(sed -n 's:.*<version>\([^<]*\)</version>.*:\1:p' "$live/appinfo/info.xml" 2>/dev/null | head -n 1)"
if [ "$found" != "$base_version" ]; then
  echo "[VERSION] ${found:-none}" >&2
  exit 3
fi

rm -rf "$stage"
mkdir "$stage"
tar -xf - -C "$stage"

(
  cd "$stage"
  find . -type f | sort | while IFS= read -r file; do
    if ! cmp -s "$file" "$live/$file"; then
      mkdir -p "$(dirname "$live/$file")"
      cp "$file" "$live/$file"
      echo "[CHANGED] ${file#./}"
    fi
  done
)

rm -rf "$stage"
