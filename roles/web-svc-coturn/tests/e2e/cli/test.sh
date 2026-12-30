#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "${here}/probe.py" "${COTURN_PROBE_ADDRESS}" "${COTURN_PROBE_PORT}"
