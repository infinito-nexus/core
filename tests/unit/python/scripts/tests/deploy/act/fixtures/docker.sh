#!/usr/bin/env bash
set -euo pipefail
printf 'docker %s\n' "$*" >>"${EVENT_LOG}"
case "$*" in
"image inspect "*) exit 1 ;;
"manifest inspect "*) [[ "${DOCKER_MIRROR_TAGGED}" == true ]] ;;
"pull "*) [[ "${DOCKER_PULL_OK}" == true ]] ;;
esac
