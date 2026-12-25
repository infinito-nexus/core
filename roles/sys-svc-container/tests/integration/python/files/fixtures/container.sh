#!/usr/bin/env bash
# Param: STUB_INFOS (env) - file that counts the `info` calls.
# Param: STUB_SILENT_INFOS (env) - number of `info` calls before the daemon answers.
# Param: STUB_LOG (env) - file that receives the image of every `run`.
case "$1" in
info)
	printf '.' >>"${STUB_INFOS:?}"
	[ "$(wc -c <"${STUB_INFOS}")" -gt "${STUB_SILENT_INFOS:?}" ]
	;;
run)
	printf '%s\n' "$3" >>"${STUB_LOG:?}"
	exec sh -c "${!#}"
	;;
*) exit 64 ;;
esac
