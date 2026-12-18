#!/usr/bin/env bash
# Param:
#   GH_TOKEN   token that creates the release
#   HEAD_REF   branch update/infinito-<tag> of the merged pull request
#   MERGE_SHA  merge commit of that pull request
set -euo pipefail

: "${GH_TOKEN:?GH_TOKEN must be set}"
head_ref="${HEAD_REF:?HEAD_REF must be set}"
merge_sha="${MERGE_SHA:?MERGE_SHA must be set}"

cd "$(dirname "$0")/../.."
changed="$(git diff --name-only "$merge_sha^" "$merge_sha" | sort | tr '\n' ' ')"
if [ "$changed" != ".github/workflows/verify.yml infinito.yml " ]; then
	echo "the merge changed more than infinito.yml and the verify caller: $changed; cut this release by hand" >&2
	exit 1
fi
latest="$(git tag --list 'v*' --sort=-v:refname | awk '/^v[0-9]+\.[0-9]+\.[0-9]+$/ && !found { print; found = 1 }')"
if [ -z "$latest" ]; then
	echo "no release tag vX.Y.Z yet; cut the first release by hand" >&2
	exit 1
fi
IFS=. read -r major minor patch <<<"${latest#v}"
next="v$major.$minor.$((patch + 1))"
gh release create "$next" --target "$merge_sha" --title "$next" --notes "Pins Infinito.Nexus core ${head_ref#update/infinito-}."
