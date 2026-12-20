#!/usr/bin/env bash
line="python"
for arg in "$@"; do line="${line} $(printf %q "${arg}")"; done
printf "%s\n" "${line}" >>"${STUB_LOG}"
exit "${STUB_PYTHON_RC:-0}"
