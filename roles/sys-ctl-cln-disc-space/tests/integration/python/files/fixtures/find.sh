#!/usr/bin/env bash
# Param: STUB_REAL_FIND (env) - the find that runs on STUB_TMP in place of /tmp.
# Param: STUB_TMP (env) - the only folder it may touch.
# Param: STUB_FAILING (env) - `find` makes it fail before it touches anything.
[ "${STUB_FAILING:?}" != find ] || exit 1
[ "$1" = /tmp ] || exit 64
shift
exec "${STUB_REAL_FIND:?}" "${STUB_TMP:?}" "$@"
