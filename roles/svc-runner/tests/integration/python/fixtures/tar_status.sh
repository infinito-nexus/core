#!/usr/bin/env bash
"${STUB_REAL_TAR:?}" "$@"
exit "${STUB_TAR_STATUS:?}"
