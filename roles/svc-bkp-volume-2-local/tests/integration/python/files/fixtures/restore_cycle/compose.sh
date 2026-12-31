#!/usr/bin/env bash
if [[ "$*" == *" up "* ]] && [[ -n "${STUB_UP_UNTIL:-}" ]]; then
    echo "${STUB_UP_UNTIL}" >"${STUB_WORKDIR}/clock"
fi
