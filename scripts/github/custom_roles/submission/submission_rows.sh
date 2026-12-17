#!/usr/bin/env bash
# Param:
#   BASE_SHA        base commit of the pull request
#   RUNNER_TEMP     runner scratch directory
#   GITHUB_OUTPUT   step output file; receives rows=<json matrix>
set -euo pipefail

base="${RUNNER_TEMP}/base_official_roles.yml"
git show "${BASE_SHA}:meta/official_roles.yml" >"${base}" || : >"${base}"
rows="$(python3 -m cli.contributing.role.submit changed --base "${base}")"
echo "rows=${rows}" >>"${GITHUB_OUTPUT}"
