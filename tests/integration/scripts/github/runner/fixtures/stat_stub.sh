#!/usr/bin/env bash
case "${*: -1}" in
/mnt) echo 2049 ;;
/var/lib/containerd) if [ "${STUB_CONTAINERD_DEV}" = missing ]; then exit 1; fi
  echo "${STUB_CONTAINERD_DEV}" ;;
*) exit 1 ;;
esac
