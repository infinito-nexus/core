#!/bin/sh
if [ "$1" = inspect ]; then
  for pods in "$@"; do :; done
  service=${pods##*/}
  [ "$service" != gone-c ] || exit 1
  up=false
  for running in ${FAKE_RUNNING}; do
    if [ "$running" = "$service" ]; then up=true; fi
  done
  echo "$up"
  exit 0
fi
name=""
for arg in "$@"; do
  case "$arg" in
  name=*) name=$(printf '%s' "$arg" | sed -e 's|^name=^/?||' -e 's|\$$||') ;;
  esac
done
for running in ${FAKE_RUNNING}; do
  if [ "$running" = "$name" ]; then echo "id-$name"; fi
done
