#!/bin/sh
# @param $1 usage in percent of a filesystem that holds images above which every unused image and the build cache go
#
# Required environment:
#   SYS_SERVICE_CLEANUP_ANONYMOUS_VOLUMES  systemd unit name that removes the anonymous volumes
#   CONTAINERD_ROOT                        directory that holds the images where Docker uses its containerd image store

set -e

limit="$1"

echo "Cleaning up anonymous Docker volumes via systemd service..."
systemctl start "${SYS_SERVICE_CLEANUP_ANONYMOUS_VOLUMES}" || exit 1
root="$(container info --format '{{.DockerRootDir}}')"
driver="$(container info --format '{{.DriverStatus}}')"
set -- "${root}"
case "${driver}" in
*io.containerd.snapshotter*) [ ! -d "${CONTAINERD_ROOT:?}" ] || set -- "${root}" "${CONTAINERD_ROOT}" ;;
esac
usage="$(df --output=pcent "$@")"
if printf '%s\n' "${usage}" | sed 1d | tr -d ' %' | awk -v limit="$limit" '$1 > limit { over = 1 } END { exit !over }'; then
  echo "A filesystem of $* exceeds ${limit}%: pruning every unused image and the build cache..."
  container system prune -a -f || exit 2
else
  echo "Every filesystem of $* is within ${limit}%: pruning stopped containers, unused networks, dangling images and dangling build cache..."
  container system prune -f || exit 2
fi
echo "Docker prune cleanup finished."
