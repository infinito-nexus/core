#!/usr/bin/env bash
set -euo pipefail

: "${LIFECYCLE_RUNS:?Missing LIFECYCLE_RUNS (N consecutive green runs)}"
: "${LIFECYCLE_INVENTORY_YAML:?Missing LIFECYCLE_INVENTORY_YAML (production inventory groups and hosts)}"
: "${LIFECYCLE_DOMAIN:?Missing LIFECYCLE_DOMAIN (production DOMAIN_PRIMARY)}"
: "${LIFECYCLE_AGENT_ACCOUNTS?Missing LIFECYCLE_AGENT_ACCOUNTS (space-separated logins, may be empty)}"
: "${LIFECYCLE_SCAN_RUNS:?Missing LIFECYCLE_SCAN_RUNS}"
: "${LIFECYCLE_HISTORY_DEPTH:?Missing LIFECYCLE_HISTORY_DEPTH}"
: "${LIFECYCLE_PROBE_TIMEOUT:?Missing LIFECYCLE_PROBE_TIMEOUT}"
: "${LIFECYCLE_OUT_DIR:?Missing LIFECYCLE_OUT_DIR}"
: "${GITHUB_REPOSITORY:?Missing GITHUB_REPOSITORY}"

PREVIOUS_PLAN="${LIFECYCLE_OUT_DIR}/previous/plan.json"
if [[ ! -f "${PREVIOUS_PLAN}" ]]; then
	echo "Missing ${PREVIOUS_PLAN}: run previous_plan.sh first." >&2
	exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "${REPO_ROOT}"
mkdir -p "${LIFECYCLE_OUT_DIR}"
INVENTORY="${LIFECYCLE_OUT_DIR}/inventory.yml"
printf '%s\n' "${LIFECYCLE_INVENTORY_YAML}" >"${INVENTORY}"

read -r -a agents <<<"${LIFECYCLE_AGENT_ACCOUNTS}"

python3 -m cli.meta.roles.lifecycle.evidence \
	--roles-dir roles \
	--runs "${LIFECYCLE_RUNS}" \
	--inventory "${INVENTORY}" \
	--production-domain "${LIFECYCLE_DOMAIN}" \
	--agent-accounts "${agents[@]}" \
	--live \
	--repo "${GITHUB_REPOSITORY}" \
	--scan-runs "${LIFECYCLE_SCAN_RUNS}" \
	--history-depth "${LIFECYCLE_HISTORY_DEPTH}" \
	--probe-timeout "${LIFECYCLE_PROBE_TIMEOUT}" \
	--previous-plan "${PREVIOUS_PLAN}" \
	--plan-out "${LIFECYCLE_OUT_DIR}/plan.json"

python3 -m cli.meta.roles.lifecycle.wave \
	--plan "${LIFECYCLE_OUT_DIR}/plan.json" \
	--roles-dir roles \
	--repo "${GITHUB_REPOSITORY}" \
	--guard-tests \
	tests.lint.ansible.roles.meta.test_lifecycle_references \
	tests.lint.ansible.roles.meta.test_eol_dependency_requires_eol_consumer \
	--commits-out "${LIFECYCLE_OUT_DIR}/commits.tsv" \
	--body-out "${LIFECYCLE_OUT_DIR}/body.md"
