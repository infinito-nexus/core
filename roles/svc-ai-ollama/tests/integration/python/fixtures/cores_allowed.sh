#!/usr/bin/env bash
set -euo pipefail
ulimit -Sc "$(ulimit -Hc)"
exec "$@"
