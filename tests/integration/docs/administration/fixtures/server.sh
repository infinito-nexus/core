#!/usr/bin/env bash
# Param $0: the program this server answers for, by the name of the link that starts this file
# Environment:
#   SERVER  directory with containers/<name>/{image,mounts,state,layer}, volumes/<name>,
#           backups/, calls.log and refused.log; mounts holds one "<destination> <volume>" line
#           per mount, <volume>.owner names who may write to a volume, refused.log lists every
#           call that ended with an error, staged and committed name the files git took
#           from another version, and no_repairs, when it exists, withholds that version
# Returns:
#    1  a change to another version while staged files wait for a commit, or files from a
#       version that is not there because the file no_repairs exists
#   64  a call the server does not know
#   75  a copy of the database of the webmail or of Postmarks while it runs and changes it
set -euo pipefail

containers="${SERVER}/containers"
volumes="${SERVER}/volumes"
readonly WEBMAIL_DB=/var/roundcube/db
readonly FLOWISE_HOME=/home/node/.flowise
readonly DECIDIM_STORAGE=/code/storage
readonly POSTMARKS_DATA=/app/.data

program="${0##*/}"
call="${program} $*"
refused() {
	local code=$?
	if ((code != 0)); then
		printf '%s: %s\n' "${code}" "${call}" >>"${SERVER}/refused.log"
	fi
}
trap refused EXIT

runs() {
	[[ "$(<"${containers}/$1/state")" == "running" ]]
}

becomes() {
	printf '%s\n' "$2" >"${containers}/$1/state"
}

located() {
	local name="${1%%:*}" path="${1#*:}" destination volume
	while read -r destination volume; do
		if [[ "${path}" == "${destination}" || "${path}" == "${destination}/"* ]]; then
			printf '%s\n' "${volumes}/${volume}${path#"${destination}"}"
			return
		fi
	done <"${containers}/${name}/mounts"
	printf '%s\n' "${containers}/${name}/layer${path}"
}

copy() {
	local side sides=()
	for side in "$@"; do
		if [[ "${side}" != *:* ]]; then
			sides+=("${side}")
			continue
		fi
		if [[ "${side}" == *":${WEBMAIL_DB}"* || "${side}" == *":${POSTMARKS_DATA}"* ]] &&
			runs "${side%%:*}"; then
			return 75
		fi
		sides+=("$(located "${side}")")
	done
	mkdir -p "${sides[1]}"
	cp -r "${sides[0]}" "${sides[1]}"
}

own() {
	local name="$1" owner="$4" place
	place="$(located "${name}:$5")"
	printf '%s\n' "${owner}" >"${place%/}.owner"
}

listed() {
	local box name
	for box in "${containers}"/*; do
		name="${box##*/}"
		if ! runs "${name}"; then
			continue
		fi
		case "$1" in
		'{{.Names}}') printf '%s\n' "${name}" ;;
		'{{.Names}} {{.Image}}') printf '%s %s\n' "${name}" "$(<"${box}/image")" ;;
		*) return 64 ;;
		esac
	done
}

replaced() {
	local box="${containers}/$1"
	mv "${box}/layer" "${SERVER}/gone-$1-$$"
	mkdir "${box}/layer"
	if [[ "$1" == "stalwart_webmail" ]]; then
		mkdir -p "${box}/layer${WEBMAIL_DB}"
		printf 'nobody\n' >"${box}/layer${WEBMAIL_DB}/sqlite.db"
	fi
}

checked_out() {
	if [[ "${2:-}" == "--" ]]; then
		[[ ! -e "${SERVER}/no_repairs" ]]
		printf '%s\n' "${@:3}" >"${SERVER}/staged"
		return
	fi
	[[ ! -e "${SERVER}/staged" ]]
}

backed_up() {
	mkdir -p "${SERVER}/backups"
	cp -r "${volumes}/." "${SERVER}/backups"
	replaced stalwart_webmail
}

deployed() {
	local box
	printf '%s flowise_data\n' "${FLOWISE_HOME}" >"${containers}/flowise/mounts"
	replaced flowise
	printf '%s decidim_uploads\n' "${DECIDIM_STORAGE}" >"${containers}/decidim/mounts"
	replaced decidim
	replaced web-app-postmarks
	replaced stalwart_webmail
	for box in "${containers}"/*; do
		becomes "${box##*/}" running
	done
}

printf '%s\n' "${call}" >>"${SERVER}/calls.log"
case "${program} ${1:-}" in
"docker ps") listed "$3" ;;
"docker cp") copy "${@:3}" ;;
"docker stop") becomes "$2" stopped ;;
"docker start" | "docker restart") becomes "$2" running ;;
"docker exec")
	[[ "$2 $3" == "--user root" ]]
	own "${@:4}"
	;;
"docker volume") printf '%s\n' "${volumes}/${*: -1}" ;;
"docker image" | "git fetch" | "git log" | "make "* | "nano "*) ;;
"git checkout") checked_out "${@:2}" ;;
"git -c")
	[[ "$5" == "commit" ]]
	mv "${SERVER}/staged" "${SERVER}/committed"
	;;
"systemctl list-unit-files") printf 'svc-bkp-volume-2-local.infinito.nexus.service enabled\n' ;;
"systemctl start") backed_up ;;
"infinito administration")
	case "$2 $3" in
	"deploy dedicated") deployed ;;
	"inventory provision" | "inventory validate") ;;
	*) exit 64 ;;
	esac
	;;
*) exit 64 ;;
esac
