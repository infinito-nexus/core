#!/usr/bin/env bash
# Param: GH_TOKEN - token allowed to read and write the repository's issues
# Param: GITHUB_REPOSITORY - owner/name whose issue is opened or updated
# Param: UPDATE_ISSUE_TITLE - exact title of the one open issue per update stream
# Param: UPDATE_ISSUE_BODY - intro paragraph above the changed files and the diff
# Param: $@ - paths whose working-tree changes the issue proposes
set -euo pipefail

: "${GH_TOKEN:?Missing GH_TOKEN}"
: "${GITHUB_REPOSITORY:?Missing GITHUB_REPOSITORY}"
: "${UPDATE_ISSUE_TITLE:?Missing UPDATE_ISSUE_TITLE}"
: "${UPDATE_ISSUE_BODY:?Missing UPDATE_ISSUE_BODY}"
(($# > 0)) || {
	echo "Usage: issue.sh <path>..." >&2
	exit 2
}

mapfile -t CHANGED_FILES < <(git diff --name-only -- "$@")
if ((${#CHANGED_FILES[@]} == 0)); then
	echo "No update changes found."
	exit 0
fi

BODY_FILE="$(mktemp)"
trap 'rm -f "${BODY_FILE}"' EXIT
{
	printf '%s\n\n### Files\n\n' "${UPDATE_ISSUE_BODY}"
	printf -- "- \`%s\`\n" "${CHANGED_FILES[@]}"
	printf '\n### Patch\n\n```diff\n'
	git diff -- "$@"
	printf '```\n'
} >"${BODY_FILE}"

ISSUE_NUMBER="$(
	gh issue list \
		--repo "${GITHUB_REPOSITORY}" \
		--state open \
		--search "in:title \"${UPDATE_ISSUE_TITLE}\"" \
		--json number,title \
		--jq ".[] | select(.title == \$ENV.UPDATE_ISSUE_TITLE) | .number" |
		head -n 1
)"

if [[ -n "${ISSUE_NUMBER}" ]]; then
	gh issue edit "${ISSUE_NUMBER}" --repo "${GITHUB_REPOSITORY}" --body-file "${BODY_FILE}"
	echo "Updated issue #${ISSUE_NUMBER}"
else
	gh issue create --repo "${GITHUB_REPOSITORY}" --title "${UPDATE_ISSUE_TITLE}" --body-file "${BODY_FILE}"
fi
