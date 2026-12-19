#!/usr/bin/env bash
: >"${@: -1}"
kill -INT $$
export PATH="${PATH#*:}"
exec cp "$@"
