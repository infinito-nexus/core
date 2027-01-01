#!/usr/bin/env bash
# Param: $1 ENGINE  vulnerability engine the job drew, empty when it drew none
# Env: INFINITO_DEPLOY_MODE  deployment mode of the job
# Env: GITHUB_STEP_SUMMARY   file that takes the warning
set -euo pipefail

ENGINE="${1?usage: report_engine.sh ENGINE}"
: "${INFINITO_DEPLOY_MODE:?INFINITO_DEPLOY_MODE is required}"

[ -n "${ENGINE}" ] || exit 0
[ "${INFINITO_DEPLOY_MODE}" = "kubernetes" ] || exit 0
[ -n "${GITHUB_STEP_SUMMARY:-}" ] || exit 0

{
	echo "> [!WARNING]"
	echo "> \`${ENGINE}\` scanned nothing in this job: \`sys-ctl-hlth-runtime\` does not run in Kubernetes mode yet."
	echo
} >>"${GITHUB_STEP_SUMMARY}"
