#!/usr/bin/env bash
# Param: STUB_ROOT (env) - the only folder it may touch.
# Param: STUB_TRASH (env) - folder that receives what was removed.
for operand in "$@"; do
	case "${operand}" in
	-*) continue ;;
	"${STUB_ROOT:?}"/*) ;;
	*) exit 64 ;;
	esac
	[ -e "${operand}" ] || continue
	mv -- "${operand}" "$(mktemp -d -p "${STUB_TRASH:?}")"
done
