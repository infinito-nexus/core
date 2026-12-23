#!/usr/bin/env bash
# Param: PYTHON  interpreter the cleanup trap tears the stack down with
# Param: DEPLOY  command standing in for the baseline deploy
set -euo pipefail

cleanup() {
	rc=$?
	"${PYTHON}" -m cli.administration.deploy.development down
	return $rc
}
trap cleanup EXIT

deploy_args=(--debug)
"${DEPLOY}" deploy "${deploy_args[@]}" --full-cycle
