#!/bin/sh
name=""
for arg in "$@"; do
  case "$arg" in
  name=*) name=$(printf '%s' "$arg" | sed -e 's|^name=^/?||' -e 's|\$$||') ;;
  esac
done
for running in ${FAKE_RUNNING}; do
  if [ "$running" = "$name" ]; then echo "id-$name"; fi
done
