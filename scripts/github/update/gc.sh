#!/usr/bin/env bash
# Param: REPOSITORY - owner/name whose update pull requests are collected
# Param: APP_LOGIN - login of the updater App whose pull requests are collected
# Param: DRY_RUN - "true" prints the plan and changes nothing, "false" acts
set -euo pipefail

: "${REPOSITORY:?Missing REPOSITORY; the workflow sets it from github.repository}"
: "${APP_LOGIN:?Missing APP_LOGIN; the workflow sets the updater App login}"
: "${DRY_RUN:?Missing DRY_RUN; set true or false}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../../.." && pwd)"
cd "${REPO_ROOT}"

args=(--sweep --repo "${REPOSITORY}" --author "${APP_LOGIN}")
case "${DRY_RUN}" in
true) args+=(--dry-run) ;;
false) ;;
*)
	echo "DRY_RUN must be true or false, got '${DRY_RUN}'" >&2
	exit 2
	;;
esac
python3 -m cli.contributing.update.supersede "${args[@]}"
