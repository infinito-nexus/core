#!/usr/bin/env bash
# Param STUB_OWNERS: folder that holds the last owner of every file under its name
set -eu
owner="$1"
shift
for file; do
	[ -e "${file}" ]
	printf '%s' "${owner}" >"${STUB_OWNERS:?}/${file##*/}"
done
