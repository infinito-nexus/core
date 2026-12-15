#!/usr/bin/env bash
printf '%s\n' "$*" >>"${STUB_LOG}"
[ "$1" = exec ] || exit 0
shift
[ "$1" = -i ] && shift
node="$1"
shift
case "$*" in
"docker stack services"*) echo "${STUB_SERVICE}" ;;
"docker service inspect"*) echo "${STUB_IMAGE}" ;;
"docker image inspect"*) [[ " ${STUB_HOLDERS} " == *" ${node} "* ]] ;;
"docker pull"*) [ "${STUB_PULL}" = ok ] ;;
"docker save"*) echo "tar of $*" ;;
"docker load"*)
	cat >/dev/null
	[ "${STUB_LOAD}" = ok ]
	;;
"docker service ps"*) echo "${STUB_TARGET}" ;;
esac
