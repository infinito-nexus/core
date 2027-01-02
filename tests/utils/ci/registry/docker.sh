#!/usr/bin/env bash
# Param STUB_REGISTRY: directory of the faked registry; tags/ holds one file per
#   pushed tag with its architectures, hold/<distro> keeps a build running until
#   the file is gone, broken/<distro> fails it, log takes every call.
set -euo pipefail

printf '%s\n' "$*" >>"${STUB_REGISTRY}/log"

tag_file() {
	printf '%s/tags/%s' "${STUB_REGISTRY}" "${1//\//_}"
}

build() {
	local image="" platform="" metadata=""
	while (($#)); do
		case "$1" in
		--output)
			image="${2#*name=}"
			image="${image%%,*}"
			;;
		--platform) platform="${2#linux/}" ;;
		--metadata-file) metadata="$2" ;;
		esac
		shift
	done
	local distro="${image##*/}"
	while [[ -e "${STUB_REGISTRY}/hold/${distro}" ]]; do
		sleep 0.05
	done
	[[ ! -e "${STUB_REGISTRY}/broken/${distro}" ]] || exit 1
	printf '{"containerimage.digest": "sha256:%s"}' "${platform}" >"${metadata}"
}

tag() {
	local target
	target="$(tag_file "$1")"
	shift
	printf '%s\n' "${@##*sha256:}" >"${target}.part"
	mv "${target}.part" "${target}"
}

inspect() {
	local target
	target="$(tag_file "$1")"
	[[ -e "${target}" ]] || exit 1
	jq -nR '{manifests: [inputs | {platform: {os: "linux", architecture: .}}]}' <"${target}"
}

case "$1 $2" in
"buildx build")
	shift 2
	build "$@"
	;;
"buildx imagetools")
	shift 4
	tag "$@"
	;;
"manifest inspect") inspect "$3" ;;
*) exit 64 ;;
esac
