#!/usr/bin/env bash
{
	printf '%s\x1f' "$@"
	printf '\n'
} >>"${STUB_LOG}"
[[ "$2" != "${STUB_REFUSES}" ]]
