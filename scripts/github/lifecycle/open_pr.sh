#!/usr/bin/env bash
set -euo pipefail

: "${GH_TOKEN:?Missing GH_TOKEN}"
: "${APP_SLUG:?Missing APP_SLUG}"
: "${LIFECYCLE_OUT_DIR:?Missing LIFECYCLE_OUT_DIR}"
: "${LIFECYCLE_BRANCH_PREFIX:?Missing LIFECYCLE_BRANCH_PREFIX}"
: "${LIFECYCLE_PR_TITLE:?Missing LIFECYCLE_PR_TITLE}"
: "${LIFECYCLE_BASE_BRANCH:?Missing LIFECYCLE_BASE_BRANCH}"
: "${GITHUB_REPOSITORY:?Missing GITHUB_REPOSITORY}"

COMMITS="${LIFECYCLE_OUT_DIR}/commits.tsv"
BODY="${LIFECYCLE_OUT_DIR}/body.md"

if [[ ! -s "${COMMITS}" ]]; then
	echo "No evidenced promotion or demotion in this wave; no pull request."
	exit 0
fi

REPO="${GITHUB_REPOSITORY}"
OWNER="${REPO%/*}"
BOT_LOGIN="${APP_SLUG}[bot]"
BOT_USER_ID="$(gh api "/users/${BOT_LOGIN}" --jq .id)"
git config user.name "${BOT_LOGIN}"
git config user.email "${BOT_USER_ID}+${BOT_LOGIN}@users.noreply.github.com"
git checkout --detach HEAD

while IFS=$'\t' read -r role path message; do
	git add -- "${path}"
	git commit -m "${message}"
	echo "Committed ${role}: ${message}"
done <"${COMMITS}"

OPEN_BRANCH="$(
	gh pr list \
		--repo "${REPO}" \
		--state open \
		--base "${LIFECYCLE_BASE_BRANCH}" \
		--limit 100 \
		--json headRefName,isCrossRepository \
		--jq "[.[] | select(.isCrossRepository == false and (.headRefName | startswith(\"${LIFECYCLE_BRANCH_PREFIX}-\")))][0].headRefName // empty"
)"
if [[ -n "${OPEN_BRANCH}" ]]; then
	BRANCH="${OPEN_BRANCH}"
else
	BRANCH="${LIFECYCLE_BRANCH_PREFIX}-$(date -u +%Y%m%d)"
fi
echo "Pushing the wave to ${BRANCH}"

git config --local --get-regexp '^includeif\..*\.path$' 2>/dev/null |
	awk '{print $2}' |
	sort -u |
	xargs -r truncate -c -s 0
git push --force \
	"https://x-access-token:${GH_TOKEN}@github.com/${REPO}.git" \
	"HEAD:refs/heads/${BRANCH}"

if [[ -n "${OPEN_BRANCH}" ]]; then
	gh pr edit "${OPEN_BRANCH}" --repo "${REPO}" \
		--title "${LIFECYCLE_PR_TITLE}" --body-file "${BODY}"
	echo "Refreshed the open wave pull request on ${OPEN_BRANCH}"
else
	gh pr create --repo "${REPO}" \
		--title "${LIFECYCLE_PR_TITLE}" --body-file "${BODY}" \
		--base "${LIFECYCLE_BASE_BRANCH}" --head "${OWNER}:${BRANCH}"
fi
