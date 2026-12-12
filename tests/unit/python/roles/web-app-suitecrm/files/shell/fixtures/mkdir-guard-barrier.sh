#!/usr/bin/env bash
if [ "$*" = "${STUB_GUARD}" ] && [ ! -e "${STUB_BARRIER}/${PPID}" ]; then
  : > "${STUB_BARRIER}/${PPID}"
  for _ in $(seq 400); do
    arrived=("${STUB_BARRIER}"/*)
    [ "${#arrived[@]}" -ge "${STUB_CONTENDERS}" ] && break
    sleep 0.05
  done
fi
exec "${STUB_POSIX_MKDIR}" "$@"
