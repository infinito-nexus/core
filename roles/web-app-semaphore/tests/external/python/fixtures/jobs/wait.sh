#!/usr/bin/env bash
# Env: SECONDS_TO_RUN  how long the job runs
set -euo pipefail

echo "runs for ${SECONDS_TO_RUN:?} s"
sleep "${SECONDS_TO_RUN}"
