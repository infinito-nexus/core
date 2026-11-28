#!/usr/bin/env bash
set -euo pipefail

# Run the agent verification scenarios.
# Inputs (env, set by the Makefile from make vars):
#   mode     - compose; empty means compose
#   scenario - a single scenario id to replay against the already-running stack
#              (no redeploy), for the edit-test loop
# Without scenario, act runs call-test-agents-local.yml, the workflow file the
# CI runs on pull requests, which deploys the agents bundle and plays every
# scenario.

_repo_root="$(cd "$(dirname "$0")/../.." && pwd)"
# shellcheck source=scripts/meta/env/load.sh
. "${_repo_root}/scripts/meta/env/load.sh"

cd "${_repo_root}"

mode="${mode:-}"
scenario="${scenario:-}"

case "${mode}" in
'' | compose) ;;
swarm)
	echo "agents-verify: no swarm path deploys the agents bundle yet; the swarm obligation of requirement 089 stays open." >&2
	echo "Fix: pass mode=compose, or omit mode." >&2
	exit 2
	;;
*)
	echo "agents-verify: mode must be compose, got '${mode}'." >&2
	exit 2
	;;
esac

if [ -n "${scenario}" ]; then
	exec "${PYTHON}" -m cli.agents.scenarios --scenario "${scenario}" ${mode:+--mode "${mode}"}
fi

ACT_WORKFLOW=".github/workflows/call-test-agents-local.yml" \
	ACT_MATRIX="${mode:+mode:${mode}}" \
	exec bash scripts/tests/deploy/act/workflow.sh
