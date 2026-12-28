#!/usr/bin/env bash
# Param: $1 space-separated roles the run may deploy, empty for every role
# Param: SINCE_RELEASE - 'true' compares with the latest release tag before HEAD, 'false' with origin/main
set -euo pipefail

: "${SINCE_RELEASE:?Missing SINCE_RELEASE}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
cd "$REPO_ROOT"

baseline_remote="$(./scripts/meta/resolve/baseline_remote.sh)"
if ! git fetch --quiet --no-tags "${baseline_remote}" main:refs/remotes/origin/main --force; then
	echo "priority_roles: fetching ${baseline_remote} main failed" >&2
fi

base=origin/main
if [[ "${SINCE_RELEASE}" == "true" ]]; then
	base="$(git describe --tags --abbrev=0 --match 'v[0-9]*.[0-9]*.[0-9]*' HEAD^)"
fi

python3 -m cli.meta.roles.applications.resolution.priority "${base}" "$1"
