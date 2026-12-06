#!/usr/bin/env bash
# Env:
#   STUB_ADDRESS    the target's bridge address
#   STUB_RESET_RC   exit status of the `down` before the target starts
#   STUB_DOWN_RC    exit status of the `down --rmi local` of the cleanup
#   STUB_REPLAY_RC  exit status of the replayed block
#   STUB_LOG        file every call appends its arguments to

printf '%s\n' "$*" >>"${STUB_LOG:?}"

case " $* " in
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
