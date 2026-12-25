#!/usr/bin/env bash
#
# Decide whether the whole pipeline of a version tag was green. A run by hand
# tests a selection only and names its jobs differently, so it proves nothing.
#
# Param:
#   TAG                version tag, present in the checkout
#   GITHUB_REPOSITORY  OWNER/NAME
#   GH_TOKEN           token that may read checks
#   GITHUB_OUTPUT      file `proven` is appended to
set -euo pipefail

: "${TAG:?Missing TAG}"
: "${GITHUB_REPOSITORY:?Missing GITHUB_REPOSITORY}"
: "${GITHUB_OUTPUT:?Missing GITHUB_OUTPUT}"

sha="$(git rev-list -n 1 "${TAG}")"
proven="$(
	gh api --method GET "repos/${GITHUB_REPOSITORY}/commits/${sha}/check-runs" \
		-f check_name="🎶 Orchestrate CI / 🏁 Finish pipeline" \
		--jq 'any(.check_runs[]; .conclusion == "success" and .app.slug == "github-actions")'
)"

echo "proven=${proven}" >>"${GITHUB_OUTPUT}"
if [[ "${proven}" != "true" ]]; then
	echo "::warning::${TAG} is not released: the pipeline of its commit ${sha} was never green"
fi
