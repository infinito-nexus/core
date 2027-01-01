#!/usr/bin/env bash
# Param: STUB_ROOT - holds a folder with the files below /app for each
#   container, the answers of `container service` in the files of `service`,
#   the state of the old container in `state`, and the subcommands that fail,
#   one per line of `broken`. With `full` the volume takes no copy, with
#   `empty` nothing of the copy arrives, with `interrupted` the first copy ends
#   the caller, and `owner` names who owns the files on the volume
set -euo pipefail

echo "$*" >>"${STUB_ROOT}/calls"
if [[ -e "${STUB_ROOT}/broken" ]] && grep --quiet --line-regexp --fixed-strings "$1" "${STUB_ROOT}/broken"; then
	echo "the engine does not answer" >&2
	exit 1
fi

case "$1 ${2:-}" in
"ps --all")
	name="${!#}"
	name="${name#name=^}"
	if [[ -d "${STUB_ROOT}/${name%\$}" ]]; then
		echo 4f2a9c1e7b3d
	fi
	;;
"inspect --type")
	case "$5" in
	*Mounts*) cat "${STUB_ROOT}/mounts" ;;
	*Status*) cat "${STUB_ROOT}/state" ;;
	*) echo sha256:0 ;;
	esac
	;;
"create --name")
	mkdir --parents "${STUB_ROOT}/volume" "${STUB_ROOT}/$3"
	ln --symbolic "${STUB_ROOT}/volume" "${STUB_ROOT}/$3/.data"
	;;
"rm "*)
	rm --recursive "${STUB_ROOT:?}/${!#}"
	;;
"pause "*)
	echo paused >"${STUB_ROOT}/state"
	;;
"stop "*)
	echo exited >"${STUB_ROOT}/state"
	;;
"unpause "* | "start "*)
	echo running >"${STUB_ROOT}/state"
	;;
"volume rm")
	if [[ -n "$(find "${STUB_ROOT}" -mindepth 2 -maxdepth 2 -name .data -type l)" ]]; then
		echo "volume is in use" >&2
		exit 1
	fi
	rm --recursive --force "${STUB_ROOT}/volume"
	;;
"cp -")
	if [[ -e "${STUB_ROOT}/full" ]]; then
		echo "no space left on device" >&2
		exit 1
	fi
	if [[ -e "${STUB_ROOT}/empty" ]]; then
		cat >/dev/null
		exit 0
	fi
	tar --extract --preserve-permissions --transform 's,^\.data,volume,' --directory "${STUB_ROOT}"
	;;
"cp "*)
	if [[ -e "${STUB_ROOT}/interrupted" ]]; then
		kill -TERM "${PPID}"
	fi
	container="${2%%:*}"
	folder="${2#*:}"
	source="${STUB_ROOT}/${container}${folder#/app}"
	if [[ ! -e "${source}" ]]; then
		echo "Error response from daemon: Could not find the file ${folder} in container ${container}" >&2
		exit 1
	fi
	owner=()
	if [[ -L "${source}" && -e "${STUB_ROOT}/owner" ]]; then
		owner=(--owner "$(cat "${STUB_ROOT}/owner")" --group "$(cat "${STUB_ROOT}/owner")")
	fi
	tar --create --dereference "${owner[@]}" --directory "$(dirname "${source}")" "$(basename "${source}")"
	;;
"service "*)
	cat "${STUB_ROOT}/service/$2"
	;;
esac
