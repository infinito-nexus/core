#!/usr/bin/env bash
if [ "$1" = -m ] && [ "$2" = cli.meta.ci.roundtrip ]; then
	printf "%s\n" "$*" >>"${STUB_PY_LOG}"
	if [ "${STUB_ENTRIES_RC}" = 0 ]; then printf "%s\n" "${STUB_ENTRIES}"; else printf "%s\n" "${STUB_ENTRIES}" >&2; fi
	exit "${STUB_ENTRIES_RC}"
fi
if [ "$1" = -m ]; then
	printf "%s\n" "$*" >>"${STUB_PY_LOG}"
	case " $* " in *" --require-discovery "*) exit "${STUB_MULTI_RC}" ;; esac
	exit 0
fi
exec "${REAL_PYTHON}" "$@"
