#!/usr/bin/env bash
set -euo pipefail

: "${GH_TOKEN:?Missing GH_TOKEN}"
: "${GITHUB_REPOSITORY:?Missing GITHUB_REPOSITORY}"
: "${LIFECYCLE_RUNS:?Missing LIFECYCLE_RUNS (N consecutive green runs)}"
: "${LIFECYCLE_OUT_DIR:?Missing LIFECYCLE_OUT_DIR}"
: "${LIFECYCLE_WORKFLOW:?Missing LIFECYCLE_WORKFLOW (workflow file of the wave)}"
: "${LIFECYCLE_PLAN_ARTIFACT:?Missing LIFECYCLE_PLAN_ARTIFACT (artifact name of the plan)}"
: "${LIFECYCLE_BASE_BRANCH:?Missing LIFECYCLE_BASE_BRANCH}"

PREVIOUS_DIR="${LIFECYCLE_OUT_DIR}/previous"
PREVIOUS_PLAN="${PREVIOUS_DIR}/plan.json"
mkdir -p "${PREVIOUS_DIR}"

mapfile -t run_ids < <(
	gh run list \
		--repo "${GITHUB_REPOSITORY}" \
		--workflow "${LIFECYCLE_WORKFLOW}" \
		--branch "${LIFECYCLE_BASE_BRANCH}" \
		--status success \
		--limit 20 \
		--json databaseId \
		--jq '.[].databaseId'
)

for run_id in "${run_ids[@]}"; do
	artifacts="$(
		gh api "repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}/artifacts" \
			--jq "[.artifacts[] | select(.name == \"${LIFECYCLE_PLAN_ARTIFACT}\" and (.expired | not))] | length"
	)"
	if [[ "${artifacts}" == "0" ]]; then
		echo "Run ${run_id} carries no ${LIFECYCLE_PLAN_ARTIFACT} artifact; trying an older one."
		continue
	fi
	gh run download "${run_id}" \
		--repo "${GITHUB_REPOSITORY}" \
		--name "${LIFECYCLE_PLAN_ARTIFACT}" \
		--dir "${PREVIOUS_DIR}"
	if [[ ! -s "${PREVIOUS_PLAN}" ]]; then
		echo "Run ${run_id}: artifact ${LIFECYCLE_PLAN_ARTIFACT} holds no plan.json." >&2
		exit 1
	fi
	echo "Previous wave plan: run ${run_id}."
	exit 0
done

printf '{"runs": %s, "verdicts": []}\n' "${LIFECYCLE_RUNS}" >"${PREVIOUS_PLAN}"
echo "No previous successful wave carries a ${LIFECYCLE_PLAN_ARTIFACT} artifact: wrote an empty previous plan, so this wave proposes no demotion."
