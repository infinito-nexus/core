#!/bin/sh
# Args:
#   $1  core directory of the image
#   $2  core directory of the data volume
set -e
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
tar -C "$1" --exclude=./wp-content --exclude=./.htaccess --exclude=./wp-includes/version.php -cf "$archive" .
tar -C "$2" --no-overwrite-dir -xf "$archive"
cp "$1/wp-includes/version.php" "$2/wp-includes/version.php"
