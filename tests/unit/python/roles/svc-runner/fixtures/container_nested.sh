#!/usr/bin/env bash
if [[ "$1 $2 $3 $5 $6" == "exec --user root bash -c" ]]; then
    printf "%s\n" "$*" >> "${STUB_LOG:?}"
    exec bash -c "$7"
fi
exec "${STUB_CONTAINER_BASE:?}" "$@"
