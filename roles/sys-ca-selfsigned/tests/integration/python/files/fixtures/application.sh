#!/usr/bin/env bash
# Param: STUB_STARTED  file that receives JAVA_TOOL_OPTIONS and then one argument per line
printf '%s\n' "${JAVA_TOOL_OPTIONS-}" "$@" >"${STUB_STARTED:?}"
