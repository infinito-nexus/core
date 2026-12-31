#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

: "${PYTHON_BIN:?missing PYTHON_BIN}"

"${PYTHON_BIN}" "${SCRIPT_DIR}/../probe/logs.py"
echo "[logs] requests and refused sign-ins reach the container logs, the planted queries and passwords do not"
