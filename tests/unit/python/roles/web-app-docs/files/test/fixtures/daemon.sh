#!/usr/bin/env bash
# Env:
#   STUB_ADDRESS    the target's bridge address
#   STUB_RESET_RC   exit status of the `down` before the target starts
#   STUB_DOWN_RC    exit status of the `down --rmi local` of the cleanup
#   STUB_REPLAY_RC  exit status of the replayed block
# Param STUB_LEFTOVER: id of a container the project label still lists after `down`, empty for none.
# Param STUB_STICKY: 1 when `rm -f` does not remove STUB_LEFTOVER, else 0.
# Param STUB_PS_RC: exit status of the project-label `ps -aq`.
# Param STUB_STICKY_VOLUME: id of a volume the project label still lists after `volume rm`, empty for none.
#   STUB_LOG        file every call appends its arguments to

printf '%s\n' "$*" >>"${STUB_LOG:?}"

case " $* " in
*" ps -aq "*label=com.docker.compose.project=*)
	if [ -n "${STUB_LEFTOVER?}" ] && { [ "${STUB_STICKY:?}" = 1 ] || ! grep -q '^rm -f' "${STUB_LOG}"; }; then
		echo "${STUB_LEFTOVER}"
	fi
	exit "${STUB_PS_RC:?}"
	;;
*" volume ls -q "*label=com.docker.compose.project=*)
	[ -z "${STUB_STICKY_VOLUME?}" ] || echo "${STUB_STICKY_VOLUME}"
	;;
*" down -v --rmi local "*) exit "${STUB_DOWN_RC:?}" ;;
*" down "*) exit "${STUB_RESET_RC:?}" ;;
*" bash -e -s "*)
	cat >/dev/null
	exit "${STUB_REPLAY_RC:?}"
	;;
*" is-system-running "*) echo running ;;
*nameserver*) printf '192.0.2.53 ' ;;
*" getent "*) echo "${STUB_ADDRESS:?} probe" ;;
*" inspect --type container "*) echo "${STUB_ADDRESS:?} " ;;
*" ps -q "*) echo stub-machine ;;
*) cat >/dev/null ;;
esac
