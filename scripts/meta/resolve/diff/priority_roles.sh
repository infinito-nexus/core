#!/usr/bin/env bash
# Param: $1 space-separated roles the run may deploy, empty for every role
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
cd "$REPO_ROOT"

baseline_remote="$(./scripts/meta/resolve/baseline_remote.sh)"
if ! git fetch --quiet --no-tags "${baseline_remote}" main:refs/remotes/origin/main --force; then
	echo "priority_roles: fetching ${baseline_remote} main failed" >&2
fi

python3 -m cli.meta.roles.applications.resolution.priority origin/main "$1"
