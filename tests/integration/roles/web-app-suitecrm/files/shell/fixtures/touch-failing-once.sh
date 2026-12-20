#!/usr/bin/env bash
if [ ! -e "${STUB_ONCE}" ]; then : > "${STUB_ONCE}"; exit 1; fi
exec /usr/bin/touch "$@"
