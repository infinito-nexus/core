#!/usr/bin/env bash
#
# Args:
#   MODE: compose, swarm for the service seen from a manager, node for its containers on one node
#   NAME: the container of a compose deploy, the service of a swarm deploy
#   DATA_DIR: directory inside the container Flowise keeps its files in
#   VOLUME: docker volume of the role, mounted at DATA_DIR from this release on
#   OWNER: user:group the Flowise process runs as
#
# Returns:
#   ABSENT without files to carry over, MOUNTED when it already mounts a volume at DATA_DIR,
#   OUTDATED when a swarm service has to be rescued on the nodes that run it,
#   RESCUED when VOLUME now holds the files of the container, which stays stopped in compose.
#   Exits 1 when the files have to be copied by hand.
set -euo pipefail

MODE="$1"
NAME="$2"
DATA_DIR="$3"
VOLUME="$4"
OWNER="$5"

lists() {
	grep -xE "$2" <<<"$1" >/dev/null
}

by_hand() {
	echo "$1 Copy its ${DATA_DIR} to a safe place, remove ${NAME}, then deploy again." >&2
	exit 1
}

if [[ "${MODE}" == "swarm" ]]; then
	services="$(container service ls --format '{{.Name}}')"
	if ! lists "${services}" "${NAME}"; then
		echo "ABSENT"
		exit 0
	fi
	targets="$(container service inspect --format '{{range .Spec.TaskTemplate.ContainerSpec.Mounts}}{{println .Target}}{{end}}' "${NAME}")"
	if lists "${targets}" "${DATA_DIR}"; then
		echo "MOUNTED"
		exit 0
	fi
	replicas="$(container service inspect --format '{{.Spec.Mode.Replicated.Replicas}}' "${NAME}")"
	if [[ "${replicas}" == "0" ]]; then
		echo "ABSENT"
		exit 0
	fi
	states="$(container service ps --filter desired-state=running --format '{{.CurrentState}}' "${NAME}")"
	lists "${states}" "Running .*" || by_hand "The service ${NAME} runs no task."
	echo "OUTDATED"
	exit 0
fi

if [[ "${MODE}" == "node" ]]; then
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
	if lists "${targets}" "${DATA_DIR}"; then
		echo "MOUNTED"
		continue
	fi

	volumes="$(container inspect --type container --format '{{range .Mounts}}{{println .Name}}{{end}}' "${old}")"
	lists "${volumes}" "${VOLUME}" || by_hand "A container of ${NAME} mounts no volume ${VOLUME}."

	image="$(container inspect --type container --format '{{.Image}}' "${old}")"
	running="$(container inspect --type container --format '{{.State.Running}}' "${old}")"
	if [[ "${MODE}" == "compose" || "${running}" == "true" ]]; then
		trap 'container "${release}" "${old}" >/dev/null' EXIT
		container "${hold}" "${old}" >/dev/null
	fi

	changes="$(container diff "${old}")"
	if lists "${changes}" "[AC] ${DATA_DIR}"; then
		# nocheck: container-cp - the old container lies on the node this script runs on
		container cp "${old}:${DATA_DIR}/." - |
			container run --rm -i --user 0:0 --entrypoint tar --mount "type=volume,src=${VOLUME},dst=${DATA_DIR}" "${image}" -xf - -C "${DATA_DIR}"
	fi

	container run --rm --user 0:0 --entrypoint chown --mount "type=volume,src=${VOLUME},dst=${DATA_DIR}" "${image}" -R "${OWNER}" "${DATA_DIR}"
	trap - EXIT
	if [[ "${MODE}" == "node" && "${running}" == "true" ]]; then
		container "${release}" "${old}" >/dev/null
	fi
	echo "RESCUED"
done
