#!/usr/bin/env bash
printf "%s\n" "$*" >>"${STUB_LOG}"
if [ -x "${STUB_BIN}/$1" ]; then exec "${STUB_BIN}/$1" "${@:2}"; fi
echo "unstubbed sudo $1" >&2
exit 97
