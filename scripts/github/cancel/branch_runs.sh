#!/usr/bin/env bash
set -euo pipefail

: "${BRANCH:?Missing BRANCH}"
: "${GH_TOKEN:?Missing GH_TOKEN}"
: "${REPOSITORY:?Missing REPOSITORY}"
CURRENT_RUN_ID="${CURRENT_RUN_ID:-}"
INCLUDE_PATHS="${INCLUDE_PATHS:-}"
KEEP_NEWEST_PER="${KEEP_NEWEST_PER:-}"
FORCE_CANCEL_AFTER_SECONDS="${FORCE_CANCEL_AFTER_SECONDS:-}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=SCRIPTDIR/lib.sh
source "${SCRIPT_DIR}/lib.sh"

require_tools
validate_include_paths
validate_keep_newest_per
validate_force_cancel_after

echo "Searching active workflow runs for branch: ${BRANCH}"

runs="$(collect_runs)"

# shellcheck disable=SC2016
run_ids="$(
	superseded_run_ids "${runs}" '
          select(.path != ".github/workflows/entry-pr-closed-cancel-workflows.yml")
          | select(
              .head_branch == $branch
              or any(.pull_requests[]?; (.head.ref // "") == $branch)
            )
    ' --arg branch "${BRANCH}"
)"

cancel_all "${run_ids}"
