#!/usr/bin/env bash
if [ "${*: -1}" = "${FAIL_COPY_TO:?}" ]; then
	exit 1
fi
exec "${REAL_CP:?}" "$@"
