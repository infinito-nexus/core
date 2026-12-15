#!/usr/bin/env bash
# shellcheck source=/dev/null
source "${CONTEXT_SH}"
PATH="${STUB_PATH}"
probe_app_http node ctr 80
