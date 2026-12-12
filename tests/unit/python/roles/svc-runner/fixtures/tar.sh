#!/usr/bin/env bash
if [[ "$3" == "-xf" ]]; then
    cat >/dev/null
    if [[ -e "${STUB_COPIED:?}" || -L "${STUB_COPIED}" ]]; then
        cp -P "${STUB_COPIED}" "$2/${STUB_CUSTOM_ENV:?}"
    fi
fi
exit 0
