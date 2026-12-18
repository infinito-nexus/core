#!/usr/bin/env bash
# Param:
#   $1          vulnerability engine the job list gives the row
#   GITHUB_ENV  file GitHub Actions reads the next steps' environment from
set -euo pipefail

engine="$1"
github_env="${GITHUB_ENV:?GITHUB_ENV must be set by GitHub Actions}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
cd "${REPO_ROOT}"

databases=(grype)
if [[ "${engine}" != "grype" ]]; then
	databases+=("${engine}")
fi
python3 -m cli.contributing.security.database --dir build/vulnerability-db --engines "${databases[@]}"
{
	echo "INFINITO_VULNERABILITY_ENGINE=${engine}"
	echo "INFINITO_VULNERABILITY_DB_HOST_PATH=${REPO_ROOT}/build/vulnerability-db"
} >>"${github_env}"
