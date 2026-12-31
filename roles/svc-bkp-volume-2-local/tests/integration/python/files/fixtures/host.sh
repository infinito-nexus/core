#!/usr/bin/env bash
# Param: $0               the program it stands in for: docker, systemctl, findmnt, btrfs, cp or sleep
# Param: STUB_LOG         file that gets one line per call of systemctl: the call and what the data root holds
# Param: STUB_ROOT        data root docker reports
# Param: STUB_FILESYSTEM  type of the filesystem below it
# Param: STUB_COPY        failing, short (one path is missing) or empty
# Param: STUB_DAEMON      silent or empty
set -euo pipefail

case "${0##*/}" in
docker)
	if [[ "$*" == *--format* ]]; then
		echo "${STUB_ROOT}"
	else
		[[ "${STUB_DAEMON}" != silent ]]
	fi
	;;
systemctl) echo "$*: $(find "${STUB_ROOT}" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | paste -sd ' ')" >>"${STUB_LOG:?}" ;;
findmnt) echo "${STUB_FILESYSTEM}" ;;
btrfs) [[ "$1 $2" == "subvolume create" ]] && mkdir "$3" ;;
cp)
	command -p cp -a "${@: -2}"
	case "${STUB_COPY}" in
	failing) exit 1 ;;
	short) rm "${*: -1}.lock" ;;
	esac
	;;
esac
