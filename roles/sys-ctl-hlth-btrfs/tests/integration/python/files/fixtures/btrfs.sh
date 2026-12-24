#!/usr/bin/env bash
# Param: STUB_DEVICES (env) - space-separated device paths of the only filesystem.
# Param: STUB_ERRORS (env) - space-separated `device:counter=value`; every other counter is 0.
# Param: STUB_LOG (env) - file that receives the device of every `device stats` call.
case "$1 $2" in
"filesystem show")
	read -ra devices <<<"${STUB_DEVICES:?}"
	printf 'Label: none  uuid: 6f1c5a3e-0b7d-4a52-9c1e-2f8d7b1a9e04\n'
	printf '\tTotal devices %d FS bytes used 12.34GiB\n' "${#devices[@]}"
	id=0
	for device in "${devices[@]}"; do
		printf '\tdevid %4d size 931.51GiB used 16.02GiB path %s\n' "$((++id))" "${device}"
	done
	;;
"device stats")
	printf '%s\n' "$3" >>"${STUB_LOG:?}"
	for counter in write_io read_io flush_io corruption generation; do
		value=0
		for error in ${STUB_ERRORS?}; do
			[ "${error%=*}" != "$3:${counter}" ] || value="${error#*=}"
		done
		printf '[%s].%-16s %s\n' "$3" "${counter}_errs" "${value}"
	done
	;;
*) exit 64 ;;
esac
