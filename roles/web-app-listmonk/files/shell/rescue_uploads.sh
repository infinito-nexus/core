#!/usr/bin/env bash
#
# Args:
#   MODE: compose, or swarm for the containers of the service on this node
#   NAME: the container of a compose deploy, the service of a swarm deploy
#   UPLOADS: directory inside the container Listmonk keeps uploaded files in
#   STORAGE: type and source of the mount the next container gets at UPLOADS
#
# Returns:
#   One line per container: MOUNTED when it already keeps its files outside, EMPTY when nobody
#   uploaded one, RESCUED when STORAGE now holds them; that container stays stopped in compose.
#   ABSENT without a container.
set -euo pipefail

MODE="$1"
NAME="$2"
UPLOADS="$3"
STORAGE="$4"

if [[ "${MODE}" == "swarm" ]]; then
	hold=pause
	release=unpause
	existing="$(container ps --all --quiet --filter "label=com.docker.swarm.service.name=${NAME}" | tac)"
else
	hold=stop
	release=start
	existing="$(container ps --all --quiet --filter "name=^${NAME}$")"
fi
if [[ -z "${existing}" ]]; then
	echo "ABSENT"
	exit 0
fi

for old in ${existing}; do
	targets="$(container inspect --type container --format '{{range .Mounts}}{{println .Destination}}{{end}}' "${old}")"
	if grep -xF "${UPLOADS}" <<<"${targets}" >/dev/null; then
		echo "MOUNTED"
		continue
	fi

	running="$(container inspect --type container --format '{{.State.Running}}' "${old}")"
	if [[ "${running}" == "true" ]]; then
		trap 'container "${release}" "${old}" >/dev/null' EXIT
		container "${hold}" "${old}" >/dev/null
	fi

	outcome="EMPTY"
	changes="$(container diff "${old}")"
	if grep -E "^A ${UPLOADS}/" <<<"${changes}" >/dev/null; then
		image="$(container inspect --type container --format '{{.Image}}' "${old}")"
		# nocheck: container-cp - the old container lies on the node this script runs on
		container cp "${old}:${UPLOADS}/." - |
			container run --rm -i --user 0:0 --entrypoint tar --mount "${STORAGE},dst=${UPLOADS}" "${image}" -xf - -C "${UPLOADS}"
		outcome="RESCUED"
	fi

	trap - EXIT
	if [[ "${running}" == "true" && ("${MODE}" == "swarm" || "${outcome}" == "EMPTY") ]]; then
		container "${release}" "${old}" >/dev/null
	fi
	echo "${outcome}"
done
