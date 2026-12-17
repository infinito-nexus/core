#!/usr/bin/env bash
# Param:
#   GITHUB_PATH   runner file the venv bin directory is appended to
# Run from the core checkout to install.
set -euo pipefail

make install-force
# shellcheck source=/dev/null
source scripts/meta/env/load.sh
echo "${VENV}/bin" >>"${GITHUB_PATH}"
