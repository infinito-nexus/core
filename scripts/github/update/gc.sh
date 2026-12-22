#!/usr/bin/env bash
# Param: REPOSITORY - owner/name whose update pull requests are collected
# Param: APP_LOGIN - login of the updater App whose pull requests are collected
# Param: COLLECTOR_LOGIN - login the collector's comments appear under (GH_TOKEN's)
# Param: RUNS_GH_TOKEN - token that may read workflow runs; GH_TOKEN closes and comments
# Param: BASE_MERGE - "true" while the lagging-base repair is enabled, else "false"
# Param: DRY_RUN - "true" prints the plan and changes nothing, "false" acts
# Param: CONFIRMED - with DRY_RUN=false: "any", or the CONFIRMED= list a dry run printed
set -euo pipefail

: "${REPOSITORY:?Missing REPOSITORY; the workflow sets it from github.repository}"
: "${APP_LOGIN:?Missing APP_LOGIN; the workflow sets the updater App login}"
: "${COLLECTOR_LOGIN:?Missing COLLECTOR_LOGIN; set the login GH_TOKEN comments as}"
: "${RUNS_GH_TOKEN:?Missing RUNS_GH_TOKEN; set a token that may read workflow runs}"
: "${BASE_MERGE:?Missing BASE_MERGE; set true or false}"
: "${DRY_RUN:?Missing DRY_RUN; set true or false}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../../.." && pwd)"
cd "${REPO_ROOT}"

args=(--sweep --repo "${REPOSITORY}" --author "${APP_LOGIN}" --collector "${COLLECTOR_LOGIN}")

switch() {
	case "$2" in
	true) args+=("$3") ;;
	false) ;;
	*)
		echo "$1 must be true or false, got '$2'" >&2
		exit 2
		;;
	esac
}

switch BASE_MERGE "${BASE_MERGE}" --base-merge
switch DRY_RUN "${DRY_RUN}" --dry-run
if [[ "${DRY_RUN}" == false ]]; then
	: "${CONFIRMED?Missing CONFIRMED; set any, or the CONFIRMED= list of a dry run}"
	args+=(--confirmed "${CONFIRMED}")
fi
python3 -m cli.contributing.update.supersede "${args[@]}"
