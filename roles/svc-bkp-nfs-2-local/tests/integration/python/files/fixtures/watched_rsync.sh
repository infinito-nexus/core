#!/usr/bin/env bash
if [ -e "${WATCHED_MARK}" ]; then
	echo present
else
	echo absent
fi >"${WATCHED_ANSWER}"
exec "${WATCHED_RSYNC}" "$@"
