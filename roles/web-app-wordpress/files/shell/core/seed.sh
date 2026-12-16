#!/bin/sh
# Args:
#   $1  core directory of the image
#   $2  core directory of the data volume
#   $3  user and group that own the data volume
set -e
cp -a "$1/." "$2/"
chown -R "$3:$3" "$2"
