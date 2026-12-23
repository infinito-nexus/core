#!/usr/bin/env bash
# Decide which part of the pipeline a pull request run needs.
# Param: DRAFT true while the pull request is a draft
# Param: REPOSITORY owner/name of the repository
# Param: HEAD_REPOSITORY owner/name of the repository the branch lives in
# Param: HEAD_SHA head commit of the pull request
# Param: FAST_CHECK name of the check green fast tests leave on that commit
# Param: GH_TOKEN token with checks: read
# Param: GITHUB_OUTPUT gets part=fast for a draft, part=deploy when the fast
#        tests of this commit are green already, else part=all; a fork's branch
#        never gets part=deploy, because a fork can write such a check itself
set -euo pipefail

: "${DRAFT:?Missing DRAFT}"
: "${REPOSITORY:?Missing REPOSITORY}"
: "${HEAD_REPOSITORY:?Missing HEAD_REPOSITORY}"
: "${HEAD_SHA:?Missing HEAD_SHA}"
: "${FAST_CHECK:?Missing FAST_CHECK}"
: "${GH_TOKEN:?Missing GH_TOKEN}"
: "${GITHUB_OUTPUT:?Missing GITHUB_OUTPUT}"

green_checks() {
	gh api --method GET "/repos/${REPOSITORY}/commits/${HEAD_SHA}/check-runs" \
		-f "check_name=${FAST_CHECK}" -f status=completed -f filter=all |
		jq '[.check_runs[] | select(.conclusion == "success" and .app.slug == "github-actions")] | length'
}

part="all"
if [[ "${DRAFT}" == "true" ]]; then
	part="fast"
elif [[ "${HEAD_REPOSITORY}" == "${REPOSITORY}" ]] && green="$(green_checks)" && ((green > 0)); then
	part="deploy"
fi

echo "part=${part}" >>"${GITHUB_OUTPUT}"
echo "Pipeline part for ${HEAD_SHA}: ${part}"
