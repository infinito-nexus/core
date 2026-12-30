#!/usr/bin/env bash
set -euo pipefail

# Run the SaaS integration workflow locally through act: every app and variant
# the agents bundle deploys, each on the part of the bundle that holds it, with
# local models only, one row after the other. CI runs the same file in parallel.
# Inputs (env):
#   whitelist - space-separated app ids to integrate (empty: diff vs main)
#   priority  - space-separated app ids to integrate first

_repo_root="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=scripts/meta/env/load.sh
. "${_repo_root}/scripts/meta/env/load.sh"

cd "${_repo_root}"

ACT_WORKFLOW=".github/workflows/call-test-agents-saas.yml" \
	ACT_INPUTS="whitelist=${whitelist:-} priority=${priority:-} modes=compose" \
	bash scripts/tests/deploy/act/workflow.sh
