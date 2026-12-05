#!/usr/bin/env bash
# Param: EVENT_LOG file every call appends its argv to, one line per call.
# Param: DOCKER_MIRROR_TAGGED true when the GHCR mirror holds the requested tag.
# Param: DOCKER_PULL_OK true when a pull succeeds.
set -euo pipefail
printf 'docker %s\n' "$*" >>"${EVENT_LOG}"
case "$*" in
"image inspect "*) exit 1 ;;
"manifest inspect "*) [[ "${DOCKER_MIRROR_TAGGED}" == true ]] ;;
"pull "*) [[ "${DOCKER_PULL_OK}" == true ]] ;;
esac
