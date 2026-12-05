#!/usr/bin/env bash
# Usage: pull_runner_image.sh <image-ref>
#   image-ref  the act runner image act or docker build reads from the local image store
set -euo pipefail

ref="${1:?Usage: pull_runner_image.sh <image-ref>}"

if [[ "${INFINITO_GHCR_MIRROR:?INFINITO_GHCR_MIRROR is not set; source scripts/meta/env/load.sh or invoke via make}" != true ]]; then
	exit 0
fi
if docker image inspect "${ref}" >/dev/null 2>&1; then
	exit 0
fi

resolver="$(dirname "${BASH_SOURCE[0]}")/../../../meta/resolve/image/service_ref.sh"
upstream="$(bash "${resolver}" svc-runner act-runner upstream)"
if [[ "${ref}" != "${upstream}" ]]; then
	exit 0
fi
mirror="$(bash "${resolver}" svc-runner act-runner mirror)"
if [[ "${mirror}" == "${upstream}" ]]; then
	exit 0
fi

if docker pull "${mirror}"; then
	docker tag "${mirror}" "${upstream}"
else
	echo "Pulling ${mirror} failed; act pulls ${upstream} itself" >&2
fi
