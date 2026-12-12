#!/bin/sh
# Args:
#   $1  core directory of the image
#   $2  core directory of the data volume
set -e
archive=$(mktemp)
staged="$2/wp-includes/version.php.staged"
trap 'rm -f "$archive" "$staged"' EXIT
tar -C "$1" --exclude=./wp-content --exclude=./.htaccess --exclude=./wp-includes/version.php -cf "$archive" .
tar -C "$2" --no-overwrite-dir -xf "$archive"
cp "$1/wp-includes/version.php" "$staged"
mv -f "$staged" "$2/wp-includes/version.php"
