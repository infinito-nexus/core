#!/bin/sh
# Param STUB_LOG: receives one line per call, the name it was called under and its arguments.
# Param STUB_DISK_BYTES: size `qemu-img info` reports.
# Param STUB_QEMU_STATUS: exit status of a machine that ends at once.
# Param STUB_UP: FIFO on which a machine says that it runs, empty for one that ends at once.
# Param STUB_OFF: FIFO that such a machine waits on before it goes down.
set -eu
printf '%s %s\n' "${0##*/}" "$*" >>"${STUB_LOG:?}"
if [ "${0##*/}" = qemu-img ]; then
	case "$1 ${5:-}" in
	"info "*) printf '{"actual-size": %s}\n' "${STUB_DISK_BYTES:?}" ;;
	"create -F")
		[ -f "$8" ]
		echo "guest on $8" >"$9"
		;;
	create*) echo "disk of $6" >"$5" ;;
	esac
	exit
fi
[ -n "${STUB_UP?}" ] || exit "${STUB_QEMU_STATUS:?}"

wait_until_launcher_traps_term() {
	for _ in $(seq 500); do
		caught="$(sed -n 's/^SigCgt:[[:space:]]*//p' "/proc/$PPID/status")"
		[ "$((0x${caught#????????} & 0x4000))" -eq 0 ] || break
	done
}

wait_until_launcher_traps_term
echo running >"$STUB_UP"
read -r _ <"${STUB_OFF:?}"
echo 'the guest went down by itself' >>"$STUB_LOG"
