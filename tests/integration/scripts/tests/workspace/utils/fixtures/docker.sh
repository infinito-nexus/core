#!/usr/bin/env bash
printf '%s\x1f' "$@" >>"${FAKE_DOCKER_CALLS}"
printf '\n' >>"${FAKE_DOCKER_CALLS}"
if [[ "$1" == build ]]; then
	cp "${!#}/Dockerfile" "${FAKE_DOCKER_DOCKERFILE}"
	printf 'GET /debian/dists/trixie/InRelease\n' >>"${FAKE_FRONTEND_LOG}"
fi
