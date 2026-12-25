#!/usr/bin/env bash
#
# Args:
#   MODE: compose or swarm
#   NAME: the container of a compose deploy, the service of a swarm deploy
#   DATA_DIR: directory inside the container Flowise keeps its files in
#   VOLUME: docker volume of the role, mounted at DATA_DIR from this release on
#   OWNER: user:group the Flowise process runs as
#
# Returns:
#   ABSENT without a previous deploy, MOUNTED when it already mounts a volume at DATA_DIR,
#   RESCUED when VOLUME now holds the files of the stopped container.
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
	lists "${targets}" "${DATA_DIR}" || by_hand "The service ${NAME} mounts no volume at ${DATA_DIR}."
	echo "MOUNTED"
	exit 0
fi

existing="$(container ps --all --quiet --filter "name=^${NAME}$")"
if [[ -z "${existing}" ]]; then
	echo "ABSENT"
	exit 0
fi

targets="$(container inspect --type container --format '{{range .Mounts}}{{println .Destination}}{{end}}' "${NAME}")"
if lists "${targets}" "${DATA_DIR}"; then
	echo "MOUNTED"
	exit 0
fi

volumes="$(container inspect --type container --format '{{range .Mounts}}{{println .Name}}{{end}}' "${NAME}")"
lists "${volumes}" "${VOLUME}" || by_hand "The container ${NAME} mounts no volume ${VOLUME}."

image="$(container inspect --type container --format '{{.Image}}' "${NAME}")"
trap 'container start "${NAME}" >/dev/null' EXIT
container stop "${NAME}" >/dev/null

changes="$(container diff "${NAME}")"
if lists "${changes}" "[AC] ${DATA_DIR}"; then
	# nocheck: container-cp - the old container lies on the node this script runs on
	container cp "${NAME}:${DATA_DIR}/." - |
		container run --rm -i --user 0:0 --entrypoint tar --mount "type=volume,src=${VOLUME},dst=${DATA_DIR}" "${image}" -xf - -C "${DATA_DIR}"
fi

container run --rm --user 0:0 --entrypoint chown --mount "type=volume,src=${VOLUME},dst=${DATA_DIR}" "${image}" -R "${OWNER}" "${DATA_DIR}"
trap - EXIT
echo "RESCUED"
