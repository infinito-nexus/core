#!/usr/bin/env bash
# Param: APP_ID - application the deploy row drills; becomes the swarm name
# Param: GITHUB_ENV - job environment file; receives SWARM_NAME=<APP_ID>
set -euo pipefail

if [[ ! "${APP_ID}" =~ ^[a-z0-9-]+(_[a-z0-9-]+)?$ ]]; then
	echo "::error title=application id::'${APP_ID}' is no application id" >&2
	exit 1
fi
echo "SWARM_NAME=${APP_ID}" >>"${GITHUB_ENV}"
