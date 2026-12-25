#!/bin/sh
# Param: STUB_JOB (env) - the only service that exists.
# Param: STUB_TASKS (env) - its `service ps` rows, newest first.
[ "$1 $2 $3" = "service ps ${STUB_JOB:?}" ] || exit 1
printf '%s' "${STUB_TASKS?}"
