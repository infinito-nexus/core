#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

: "${STALWART_TOOL_CHECK:?missing STALWART_TOOL_CHECK}"
if [[ "${STALWART_TOOL_CHECK}" != "true" ]]; then
	echo "SKIP: Stalwart is only a dependency of this deploy."
	exit 0
fi

: "${PYTHON_BIN:?missing PYTHON_BIN}"

"${PYTHON_BIN}" "${SCRIPT_DIR}/../probe/stalwart.py" recovery
