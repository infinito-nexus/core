#!/bin/sh
# Param: $@ - docker volume names
# Returns: one line per given volume that exists on this host and holds a non-empty file; a volume marked with .infinito-ha-partial holds a copy or a creation that broke off and is left out; a second line with @ha-config behind the name when an HA instance of PostgreSQL or OpenLDAP ran on it and left a configuration the standalone form cannot use
set -eu

listed="$(container volume ls -q)"
for name in "$@"; do
  printf '%s\n' "$listed" | grep -qxF -- "$name" || continue
  root="$(container volume inspect --format '{{.Mountpoint}}' "$name")"
  if [ -e "${root}/.infinito-ha-partial" ]; then continue; fi
  held="$(find "$root" -ignore_readdir_race -type f -size +0 -print -quit)"
  [ -n "$held" ] || continue
  printf '%s\n' "$name"
  replaced="$(find "$root" -maxdepth 3 -ignore_readdir_race -type f -name postgresql.base.conf -print -quit)"
  if [ -e "${root}/data.mdb" ] && [ -e "${root}/.instance.lock" ]; then replaced=1; fi
  [ -z "$replaced" ] || printf '%s@ha-config\n' "$name"
done
