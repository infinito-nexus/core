#!/usr/bin/env bash
# nocheck: mirrored-unit-test - roles/web-app-postmarks/tests/external/python/test_keeps_bookmarks.py runs it on a real container of the image
# Param: $1 - the container an earlier deploy made
# Param: $2 - the volume the next container mounts
# Param: $3 - the folder of the data in both containers
# Param: $4 - the exit status when a person has to decide
# Param: $5 - the file that marks half a copy on the disk of this server, where
#   no cleanup of containers finds it
set -euo pipefail

old="${1:?container}"
volume="${2:?volume}"
folder="${3:?folder}"
refused="${4:?exit status}"
mark="${5:?mark}"
looking="${old}-looking"

named() {
	container ps --all --quiet --filter "name=^$1\$"
}

state_of() {
	container inspect --type container --format '{{.State.Status}}' "$1"
}

newest() {
	find "$1" -type f -printf '%TY-%Tm-%Td %TH:%TM %P\n' | sort | tail --lines 1
}

refuse() {
	printf '%s\n' "$@"
	exit "${refused}"
}

copy() {
	# nocheck: container-cp - both containers lie on the server that runs this, and only a paused one holds still
	container cp "$@"
}

unpack() {
	mkdir "$1"
	tar --extract --no-same-owner --strip-components 1 --directory "$1" --file "$1.tar"
	tar --list --verbose --numeric-owner --file "$1.tar" | tr --squeeze-repeats ' ' | cut --delimiter ' ' --fields 1,2,6- | sort >"$1.rights"
}

same() {
	diff --recursive --brief "$1" "$2" && diff "$1.rights" "$2.rights"
}

drop_helper() {
	local found
	found="$(named "${looking}")"
	if [[ -n "${found}" ]]; then
		container rm "${looking}" >/dev/null
	fi
}

drop_half() {
	if [[ -e "${mark}" ]]; then
		container volume rm --force "${volume}" >/dev/null && rm "${mark}"
	fi
}

found="$(named "${old}")"
if [[ -z "${found}" ]]; then
	if [[ -e "${mark}" ]]; then
		drop_helper
		refuse "There is no container ${old} any more, and the file ${mark} marks a copy into the volume ${volume} that broke off. The volume may hold only a part of the bookmarks." \
			"Look for a backup of the bookmarks first. Then choose, and deploy again:" \
			"To start on what the volume holds: rm ${mark}" \
			"To start without any bookmark: container volume rm --force ${volume}, then rm ${mark}"
	fi
	exit 0
fi
mounted="$(container inspect --type container --format '{{range .Mounts}}{{println .Destination}}{{end}}' "${old}")"
if grep --quiet --line-regexp --fixed-strings "${folder}" <<<"${mounted}"; then
	rm --force "${mark}"
	exit 0
fi

drop_helper
drop_half
state="$(state_of "${old}")"
image="$(container inspect --type container --format '{{.Image}}' "${old}")"
scratch="$(mktemp --directory)"
resume=""

clean_up() {
	local status=$?
	trap '' HUP INT TERM
	set +e
	if [[ "${status}" -ne 0 && -n "${resume}" ]]; then
		container "${resume}" "${old}" >/dev/null
		state="$(state_of "${old}")"
		if [[ "${state}" != running && "${state}" != restarting ]]; then
			echo "The app is down, because ${old} did not come back. Bring it back: container ${resume} ${old}" >&2
			status=1
		fi
	fi
	rm --recursive --force "${scratch}"
	drop_helper
	drop_half
	exit "${status}"
}
trap clean_up EXIT
trap 'exit 130' HUP INT TERM

case "${state}" in
running)
	resume=unpause
	container pause "${old}" >/dev/null
	;;
paused)
	resume=unpause
	;;
restarting)
	resume=start
	container stop "${old}" >/dev/null
	;;
esac

if ! copy "${old}:${folder}" - >"${scratch}/old.tar" 2>"${scratch}/answer"; then
	if grep --quiet --fixed-strings "Could not find the file ${folder} " "${scratch}/answer"; then
		refuse "The container ${old} never had the folder ${folder}, so it holds no bookmarks, and there is nothing to copy into the volume ${volume}." \
			"Remove it, then deploy again: container rm --force ${old}"
	fi
	cat "${scratch}/answer" >&2
	exit 1
fi
container create --name "${looking}" --mount "type=volume,src=${volume},dst=${folder},volume-nocopy" "${image}" >/dev/null
copy "${looking}:${folder}" - >"${scratch}/next.tar"
unpack "${scratch}/old"
unpack "${scratch}/next"

if ! same "${scratch}/old" "${scratch}/next" >"${scratch}/apart"; then
	if [[ -n "$(ls --almost-all "${scratch}/next")" ]]; then
		if diff --recursive --brief "${scratch}/old" "${scratch}/next" >/dev/null; then
			echo "The files are the same, but not their owner or mode, < in the container and > on the volume:"
			cat "${scratch}/apart"
		fi
		refuse "The container ${old} holds bookmarks that lie on no volume, and the volume ${volume} already holds others. The deploy would delete those of the container." \
			"Last change in the container: $(newest "${scratch}/old")" \
			"Last change on the volume: $(newest "${scratch}/next")" \
			"The volume may hold an older copy of the container, from a deploy that stopped before it replaced the container." \
			"Drop the set you do not need, then deploy again. When the container does not run, do it today, because the daily cleanup deletes stopped containers:" \
			"To keep the bookmarks of the container: container volume rm ${volume}" \
			"To keep the bookmarks of the volume: container rm --force ${old}"
	fi
	mkdir --parents "$(dirname "${mark}")"
	touch "${mark}"
	sync "${mark}"
	copy - "${looking}:$(dirname "${folder}")" <"${scratch}/old.tar"
	copy "${looking}:${folder}" - >"${scratch}/kept.tar"
	unpack "${scratch}/kept"
	same "${scratch}/old" "${scratch}/kept" >&2
	rm "${mark}"
fi
trap '' HUP INT TERM
container rm --force "${old}" >/dev/null
resume=""
echo "KEPT: ${folder} of ${old} lies on the volume ${volume}, and ${old} is removed."
echo "The app is down until this deploy ends, once on this server. When the deploy stops before that, deploy again."
