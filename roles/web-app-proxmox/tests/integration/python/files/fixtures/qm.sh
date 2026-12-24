#!/bin/sh
# Param STUB_LOG: receives one line per call.
# Param STUB_VMS: folder that holds the configuration of every VM under its id.
# Param STUB_QM_FAILS: option whose call fails, empty when every call works.
set -eu
printf 'qm %s\n' "$*" >>"${STUB_LOG:?}"
verb="$1"
vm="${STUB_VMS:?}/$2"
case "$verb" in
create) [ ! -e "$vm" ] ;;
*) [ -e "$vm" ] ;;
esac
case "$verb" in
config)
	cat "$vm"
	exit
	;;
destroy)
	rm "$vm"
	exit
	;;
template)
	echo 'template: 1' >>"$vm"
	exit
	;;
esac
shift 2
while [ "$#" -gt 0 ]; do
	[ "$1" != "${STUB_QM_FAILS?}" ] || exit 1
	printf '%s: %s\n' "${1#--}" "$2" >>"$vm"
	shift 2
done
