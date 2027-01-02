#!/bin/sh
set -e
find "${1}/etc/entrypoint.d/" -type f -name '*.sh' | sort -V | while IFS= read -r hook; do
  # shellcheck source=/dev/null
  (. "${hook}")
done
