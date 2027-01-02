#!/bin/sh
# Param: every argument goes to dockerd unchanged
# Param: DOCKER_TLS_CERTDIR is where the entrypoint of the image writes its keys
# Param: GITEA_ACTIONS_CLIENT_DIR receives the client keys once jobs can start
# Param: GITEA_ACTIONS_JOB_ARCHIVE names the archive of the one image jobs run in
set -eu

: "${DOCKER_TLS_CERTDIR:?names no directory}"
: "${GITEA_ACTIONS_CLIENT_DIR:?names no directory}"
: "${GITEA_ACTIONS_JOB_ARCHIVE:?names no archive}"

rm -f "${GITEA_ACTIONS_CLIENT_DIR}"/*.pem
dockerd-entrypoint.sh "$@" &
engine=$!
trap 'rm -f "${GITEA_ACTIONS_CLIENT_DIR}"/*.pem; kill "${engine}"; wait "${engine}"; exit' TERM
until docker info > /dev/null 2>&1; do
	kill -0 "${engine}"
	sleep 1
done
# nocheck: raw-docker  this runs inside the image of the engine, which has no `container` wrapper
docker image load --input "${GITEA_ACTIONS_JOB_ARCHIVE}"
cp "${DOCKER_TLS_CERTDIR}"/client/*.pem "${GITEA_ACTIONS_CLIENT_DIR}"
wait "${engine}"
