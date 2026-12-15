#!/usr/bin/env bash
echo "$*" >> "${EXEC_LOG}"
shift 4
exec "${STUB_PYTHON}" "$@"
