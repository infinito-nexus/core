#!/usr/bin/env bash
# Env:
#   IMAGE_TAG            tag the images get (required)
#   INFINITO_DISTROS     distributions main needs an image of (required)
#   TESTED_RUN           page of the run to take over; empty takes nothing over
#   TESTED_PULL          number of its pull request
#   TESTED_IMAGES        space-separated <distro>@<digest> of its images
#   REASON               why there is no run to take over (required without TESTED_RUN)
#   GITHUB_STEP_SUMMARY  file the sentence is appended to (required)
#   GITHUB_OUTPUT        file `part=same-tree` is appended to once every image has the tag (required)
set -euo pipefail

: "${IMAGE_TAG:?Missing IMAGE_TAG}"
: "${INFINITO_DISTROS:?Missing INFINITO_DISTROS}"
: "${GITHUB_STEP_SUMMARY:?Missing GITHUB_STEP_SUMMARY}"
: "${GITHUB_OUTPUT:?Missing GITHUB_OUTPUT}"

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
resolve="${script_dir}/../meta/resolve"

say() {
	echo "$1" | tee -a "${GITHUB_STEP_SUMMARY}"
}

test_everything() {
	say "Nothing was taken over, this run tests everything itself: $1."
	exit 0
}

if [[ -z "${TESTED_RUN:-}" ]]; then
	test_everything "${REASON:?Missing REASON}"
fi

owner="$("${resolve}/repository/owner.sh")"
name="$("${resolve}/repository/name.sh")"
run="[run ${TESTED_RUN##*/}](${TESTED_RUN})"

for entry in ${TESTED_IMAGES:?Missing TESTED_IMAGES}; do
	image="ghcr.io/${owner}/${name}/${entry%%@*}"
	if ! docker buildx imagetools create --tag "${image}:${IMAGE_TAG}" "${image}@${entry#*@}"; then
		test_everything "the ${entry%%@*} image of ${run} could not get the tag of this commit"
	fi
done

missing="$(REGISTRY=ghcr.io OWNER="${owner}" REPO_PREFIX="${name}" CI_TAG="${IMAGE_TAG}" "${resolve}/missing/ci_images.sh")"
if [[ "${missing}" != "false" ]]; then
	test_everything "the registry does not serve every image of ${run} for every architecture"
fi

say "Lint, tests and images were taken over from ${run} of pull request #${TESTED_PULL:?Missing TESTED_PULL}, which tested exactly this tree."
echo "part=same-tree" >>"${GITHUB_OUTPUT}"
