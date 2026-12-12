#!/usr/bin/env bash
for _ in $(seq 200); do
  [ -z "${STUB_DF_WAIT_FOR:-}" ] || [ -s "${STUB_DF_WAIT_FOR}" ] && break
  sleep 0.05
done
printf "%s\n" "$*" >>"${STUB_DF_LOG}"
printf "Avail\n%s\n" "$(cat "${STUB_FREE_GB_FILE}")"
