#!/usr/bin/env bash
# Env:
#   STUB_ADDRESS  the target's bridge address
#   STUB_DOWN_RC  exit status of `docker compose ... down`

case " $* " in
*" down "*) exit "${STUB_DOWN_RC:?}" ;;
*" is-system-running "*) echo running ;;
*nameserver*) printf '192.0.2.53 ' ;;
*" getent "*) echo "${STUB_ADDRESS:?} probe" ;;
*" inspect --type container "*) echo "${STUB_ADDRESS:?} " ;;
*" ps -q "*) echo stub-machine ;;
*) cat >/dev/null ;;
esac
