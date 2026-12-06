#!/usr/bin/env bash
# Env:
#   STUB_ADDRESS  the target's bridge address
#   STUB_DOWN_RC  exit status of `docker compose ... down`
#   STUB_REPLAY_RC  exit status of the replayed block

case " $* " in
*" down "*) exit "${STUB_DOWN_RC:?}" ;;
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
