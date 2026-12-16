#!/usr/bin/env bash
# Param:
#   GH_TOKEN  value of the secret INFINITO_ROLE_TOKEN; pushes the branch and opens the pull request
set -euo pipefail

: "${GH_TOKEN:?secret INFINITO_ROLE_TOKEN is not set; see README.md}"

cd "$(dirname "$0")/../.."
repository="$(sed -n 's/^  repository: "\(.*\)"$/\1/p' infinito.yml)"
tag="$(git ls-remote --tags --refs "$repository" | sed -nE 's#^.*refs/tags/(v[0-9]+\.[0-9]+\.[0-9]+)$#\1#p' | sort -V | tail -n 1)"
if [ -z "$tag" ]; then
	echo "$repository has no release tag vX.Y.Z" >&2
	exit 1
fi
commit="$(git ls-remote "$repository" "refs/tags/$tag^{}" | cut -f1)"
if [ -z "$commit" ]; then
	commit="$(git ls-remote "$repository" "refs/tags/$tag" | cut -f1)"
fi
bash .github/scripts/pin.sh "$tag" "$commit"
if git diff --quiet; then
	echo "infinito.yml already pins $tag"
	exit 0
fi
branch="update/infinito-$tag"
if git ls-remote --exit-code --heads origin "$branch" >/dev/null; then
	echo "$branch exists already"
	exit 0
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git switch -c "$branch"
git commit -am "Pin Infinito.Nexus core $tag"
git push origin "$branch"
gh pr create --head "$branch" --title "Pin Infinito.Nexus core $tag" --body "Pins infinito.yml and the verify caller to core $tag ($commit)."
gh pr merge "$branch" --auto --squash
