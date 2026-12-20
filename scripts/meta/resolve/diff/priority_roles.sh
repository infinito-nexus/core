#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
cd "$REPO_ROOT"

baseline_remote="$(./scripts/meta/resolve/baseline_remote.sh)"
if ! git fetch --quiet --no-tags --depth=50 "${baseline_remote}" main:refs/remotes/origin/main --force >/dev/null 2>&1; then
	if ! git fetch --quiet --no-tags "${baseline_remote}" main:refs/remotes/origin/main --force >/dev/null 2>&1; then
		echo "priority_roles: fetching ${baseline_remote} main failed; the priority line stays empty" >&2
	fi
fi

python3 -m cli.meta.roles.applications.resolution.priority origin/main
