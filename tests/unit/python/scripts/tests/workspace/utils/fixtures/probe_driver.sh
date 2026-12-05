#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=/dev/null
source "${CACHE_SH}"
infra_cache() { printf 'package-cache-frontend\n'; }
infra_docker() { cat "${FAKE_FRONTEND_LOG}"; }
probe_did_inner_build
