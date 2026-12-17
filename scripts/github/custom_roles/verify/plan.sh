#!/usr/bin/env bash
# Param:
#   $1             checkout of the i8-role-<name> repository
#   $2             role placed under roles/<role>
#   $3             file the job list is written to
#   GITHUB_OUTPUT  file GitHub Actions reads the step outputs from; receives jobs=<job list>
set -euo pipefail

repository="$1"
role="$2"
list="$3"
output="${GITHUB_OUTPUT:?GITHUB_OUTPUT must be set by GitHub Actions}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
cd "${REPO_ROOT}"

python3 -m cli.contributing.role.verify jobs --role "${role}" --output "${list}"
python3 -m cli.contributing.role.verify check --repository "${repository}" --role "${role}" --job-list "${list}"
echo "jobs=$(cat "${list}")" >>"${output}"
