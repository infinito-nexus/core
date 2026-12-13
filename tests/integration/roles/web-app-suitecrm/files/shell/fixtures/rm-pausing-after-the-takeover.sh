#!/usr/bin/env bash
/usr/bin/rm "$@" || exit
[ "$*" = "-rf ${STUB_LOCK}" ] || exit 0

[ -e "${STUB_ONCE}" ] && exit 0
: > "${STUB_ONCE}"
for _ in $(seq 400); do [ -e "${STUB_GO}" ] && exit 0; sleep 0.05; done
