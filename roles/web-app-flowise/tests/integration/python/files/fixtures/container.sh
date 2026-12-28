#!/usr/bin/env bash
# Environment:
#   STUB_HOST  directory with containers/<name>/{image,mounts,layer,service}, volumes/<name>
#              and services/<name>/{targets,replicas,states}
#              mounts holds one "<destination> <volume>" line per mount, targets one target per line,
#              states one line per task, service the name of the service a container belongs to,
#              whose containers count as the newer the later their names sort
#   STUB_LOG   file every call is appended to
#   STUB_FAIL  subcommand that ends with an error, empty for none
set -euo pipefail

printf '%s\n' "$*" >>"${STUB_LOG}"
containers="${STUB_HOST}/containers"

list() {
	local name box
	name="${*: -1}"
	if [[ "${name}" == label=* ]]; then
		for box in "${containers}"/*/service; do
			if [[ -e "${box}" && "$(<"${box}")" == "${name##*=}" ]] &&
				[[ "$1" == "--all" || ! -e "${box%/service}/stopped" ]]; then
				basename "${box%/service}"
			fi
		done | sort --reverse
		return
	fi
	name="${name#name=^}"
	name="${name%\$}"
	if [[ ! -d "${containers}/${name}" ]]; then
		return
	fi
	if [[ "$1" == "--all" || ! -e "${containers}/${name}/stopped" ]]; then
		printf '%s\n' "${name}"
	fi
}

inspect() {
	local box="${containers}/$5"
	case "$4" in
	*Destination*) cut -d ' ' -f 1 "${box}/mounts" ;;
	*Name*) cut -d ' ' -f 2 "${box}/mounts" ;;
	*Image*) cat "${box}/image" ;;
	*Running*) if [[ -e "${box}/stopped" ]]; then echo false; else echo true; fi ;;
	*) return 64 ;;
	esac
}

service() {
	case "$1" in
	ls) ls "${STUB_HOST}/services" ;;
	inspect)
		case "$3" in
		*Mounts*) cat "${STUB_HOST}/services/$4/targets" ;;
		*Replicas*) cat "${STUB_HOST}/services/$4/replicas" ;;
		*) return 64 ;;
		esac
		;;
	ps) cat "${STUB_HOST}/services/${*: -1}/states" ;;
	*) return 64 ;;
	esac
}

changed() {
	find "${containers}/$1/layer" -mindepth 1 -printf 'A /%P\n'
}

copy_out() {
	tar -cf - -C "${containers}/${1%%:*}/layer${1#*:}" .
}

run() {
	local entrypoint="" source="" target="" user="" stdin=/dev/null argument
	while [[ "$1" == -* ]]; do
		case "$1" in
		--rm) shift ;;
		-i)
			stdin=/dev/stdin
			shift
			;;
		--user)
			user="$2"
			shift 2
			;;
		--entrypoint)
			entrypoint="$2"
			shift 2
			;;
		--mount)
			source="${2#*src=}"
			source="${STUB_HOST}/volumes/${source%%,*}"
			target="${2#*dst=}"
			shift 2
			;;
		*) return 64 ;;
		esac
	done
	shift
	if [[ "${user}" != "0:0" ]]; then
		return 77
	fi
	local rewritten=()
	for argument in "$@"; do
		rewritten+=("${argument/#"${target}"/"${source}"}")
	done
	"${entrypoint}" "${rewritten[@]}" <"${stdin}"
}

command="$1"
shift
if [[ "${command}" == "${STUB_FAIL}" ]]; then
	exit 125
fi
case "${command}" in
ps) list "$@" ;;
inspect) inspect "$@" ;;
service) service "$@" ;;
start) rm -f "${containers}/$1/stopped" ;;
stop) touch "${containers}/$1/stopped" ;;
pause) mkdir "${containers}/$1/paused" ;;
unpause) rmdir "${containers}/$1/paused" ;;
diff) changed "$1" ;;
cp) copy_out "$1" ;;
run) run "$@" ;;
*) exit 64 ;;
esac
