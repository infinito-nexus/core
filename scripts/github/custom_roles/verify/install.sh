#!/usr/bin/env bash
# Param:
#   GITHUB_PATH  file GitHub Actions reads the next steps' PATH entries from
set -euo pipefail

github_path="${GITHUB_PATH:?GITHUB_PATH must be set by GitHub Actions}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
cd "${REPO_ROOT}"

make install-force
# shellcheck source=scripts/meta/env/load.sh
source scripts/meta/env/load.sh # nocheck: coding.shell-lint -- SC1091 load.sh is sourced from the repository root the script cds into
echo "${VENV:?scripts/meta/env/load.sh must set VENV}/bin" >>"${github_path}"
