#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-wordpress/tests/integration/python/test_pod.py
# Args:
#   $1  core directory of the image
#   $2  core directory of the data volume, which another user may own
set -e
cp -R "$1/." "$2/"
