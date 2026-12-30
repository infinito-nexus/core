#!/usr/bin/env bash
# Env:
#   RUNNER_ENVIRONMENT  what the runner says about itself; a github-hosted machine is thrown away
#                       after its job, so nothing is freed there
set -euo pipefail

if [ "${RUNNER_ENVIRONMENT:-}" = github-hosted ]; then
	echo "cleanup_docker.sh frees nothing: this GitHub-hosted machine ends with its job"
	exit 0
fi

echo "=== Cleanup ==="
docker buildx prune -af || true   # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
docker builder prune -af || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
docker image prune -af || true    # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
docker container prune -f || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
echo
echo "=== Disk pressure: AFTER CLEANUP ==="
df -h
echo
docker system df || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
docker buildx du || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
