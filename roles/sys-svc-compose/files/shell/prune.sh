#!/bin/bash

set -euo pipefail

# Param keep_label: <key>=<value> of the image label whose images survive the image prune.
keep_label="${1:?usage: prune.sh <keep label key=value>}"
floor_mib="${PRUNE_FREE_FLOOR_MIB:?Missing PRUNE_FREE_FLOOR_MIB}"
repeat_below_percent="${PRUNE_REPEAT_BELOW_PERCENT:?Missing PRUNE_REPEAT_BELOW_PERCENT}"
last_free_mib="${PRUNE_LAST_FREE_MIB?Missing PRUNE_LAST_FREE_MIB}"

free_mib() {
  df --output=avail -BM "$@" 2>/dev/null | sed 1d | tr -d ' M' | paste -sd ' ' -
}

if root="$(container info --format '{{.DockerRootDir}}' 2>/dev/null)" &&
  both="$(free_mib "${root}" /)" && [ -n "${both}" ]; then
  free="${both%% *}"
  host="${both##* }"
  if [ "${host}" -lt "${free}" ] &&
    [ $((host * 100)) -lt $((floor_mib * repeat_below_percent)) ]; then
    echo "/ has ${host} MiB free, below ${repeat_below_percent}% of the ${floor_mib} MiB floor and less than Docker data root ${root}"
  elif [ "${free}" -ge "${floor_mib}" ]; then
    echo "Docker data root ${root} has ${free} MiB free, at or above the ${floor_mib} MiB floor: prune skipped"
    exit 0
  elif [ -n "${last_free_mib}" ] &&
    [ $((last_free_mib * 100)) -ge $((floor_mib * repeat_below_percent)) ] &&
    [ $((free * 100)) -gt $((last_free_mib * repeat_below_percent)) ]; then
    echo "Docker data root ${root} has ${free} MiB free, above ${repeat_below_percent}% of the ${last_free_mib} MiB the last prune of this run kept: prune skipped"
    exit 0
  fi
fi

echo "Docker disk usage before cleanup:"
container system df || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

container container prune -f || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
container image prune -af --filter "label!=${keep_label}" || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
container volume prune -f || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

container buildx prune -af || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
container builder prune -af || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

echo "Docker disk usage after cleanup:"
container system df || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

if [ -n "${root}" ] && kept="$(free_mib "${root}")" && [ -n "${kept}" ] && [ "${kept}" -lt "${floor_mib}" ]; then
  echo "Docker data root ${root} kept ${kept} MiB free after the prune, below the ${floor_mib} MiB floor"
fi
