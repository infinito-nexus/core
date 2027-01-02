#!/usr/bin/env bash
# Param: $1  the lib.sh that holds deploy_domain
set -euo pipefail
export SCRIPT=lib.sh
# shellcheck source=/dev/null
source "$1"
deploy_domain
