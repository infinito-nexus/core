#!/bin/sh
printf "%s\n" "$@" > "${STUB_CALLS:?}"
printf '%s' "${STUB_CODE:?}"
exit "${STUB_EXIT:?}"
