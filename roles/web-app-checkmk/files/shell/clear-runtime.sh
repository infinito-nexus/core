#!/usr/bin/env sh
# Param CHECKMK_RUNTIME_DIR: runtime directory of the site; the first start of a container has none yet.
set -eu

[ -d "${CHECKMK_RUNTIME_DIR:?}" ] || exit 0
find "${CHECKMK_RUNTIME_DIR}" -type f \( -name '*.pid' -o -name pid \) -delete
