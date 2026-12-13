#!/usr/bin/env bash
# shellcheck disable=SC2154
printf "%s\n" "${cmd}" >>"${STUB_LOG}"
if [[ "${cmd}" == tar* ]]; then tar -C "${STUB_SHOTS}" -cf - .; fi
