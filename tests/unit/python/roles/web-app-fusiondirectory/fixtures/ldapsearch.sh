#!/usr/bin/env bash
printf '%s' "${STUB_LDIF?}"
if [[ -n "${STUB_ARGS_ATTRIBUTE?}" ]]; then
    printf '%s: %s\n' "${STUB_ARGS_ATTRIBUTE}" "$*"
fi
exit "${STUB_EXIT:?}"
