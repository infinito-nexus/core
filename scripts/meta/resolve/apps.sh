#!/usr/bin/env bash
set -euo pipefail

# Resolve the CI deploy matrix for one chunk of one sweep. The pipeline itself
# (two discovery queries, the axis rotations, the chunk split) lives in
# cli.meta.ci.matrix, shared with the deploy-plan table, so the matrix this
# emits and the plan the summary renders can never disagree. Every entry is one
# role#variant row carrying the mode, onion state, distro, filesystem and CPU
# architecture it was assigned, plus the runner label that architecture needs.
#
# Inputs via env (defaults live in default.env, the single source of truth):
#   INFINITO_CI_CHUNK              chunk index to emit (required)
#   INFINITO_CI_SWEEP              sweep number driving the axis rotations
#   INFINITO_CI_OFFSET             regular rows to skip before filling the chunks
#   INFINITO_MODES                 'auto' or a subset of 'host compose swarm'
#   INFINITO_WHITELIST             optional space-separated app ids to keep
#   INPUT_WHITELIST                whitelist as a person typed it into a workflow, empty when the diff supplied it; unset outside of one
#   INFINITO_PRIORITY              optional space-separated app ids to lead
#   INFINITO_NETWORK               auto|clearnet|tor|multi
#   INFINITO_MIGRATION             auto|enabled|latest|disabled
#   INFINITO_DISTROS               distro pool the rows are spread over; empty: all
#   INFINITO_DOCKER_FILESYSTEM_ALLOWED  filesystem pool; empty: all
#   INFINITO_ARCHITECTURES         architecture pool; empty: amd64 and arm64
#   INFINITO_LIFECYCLES            lifecycle envelope for discovery; default from the run's context in meta/lifecycle.yml
#   INFINITO_DISCOVERY_SORT        complexity --sort spec (coverage-first)
#   INFINITO_CI_AGENTS_BUNDLE      true keeps the rows the agents bundle deploys
#   INFINITO_REQUIRED_STORAGE      per-runner CI storage budget
#   INFINITO_APP_DISCOVERY_RUNNER  host|docker
#
# Output: JSON array of matrix entries to stdout (single line, always valid).

PYTHON="${PYTHON:-python3}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "scripts/meta/env/load.sh" ]]; then
	# shellcheck source=scripts/meta/env/load.sh
	source "scripts/meta/env/load.sh"
fi
# shellcheck source=scripts/meta/compose.sh
source scripts/meta/compose.sh

json_compact_array() {
	jq -c 'if type=="array" then . else [] end'
}

run_meta_cli() {
	case "${INFINITO_APP_DISCOVERY_RUNNER:?INFINITO_APP_DISCOVERY_RUNNER must be set}" in
	host)
		"${PYTHON}" "$@"
		;;
	docker)
		NIX_CONFIG="${NIX_CONFIG:-}" \
			INFINITO_DISTRO="${INFINITO_DISTRO}" \
			infinito_compose exec -T infinito "${PYTHON}" "$@"
		;;
	*)
		echo "apps.sh: unknown INFINITO_APP_DISCOVERY_RUNNER='${INFINITO_APP_DISCOVERY_RUNNER}' (expected: host|docker)" >&2
		exit 2
		;;
	esac
}

named=()
if [[ -v INPUT_WHITELIST ]]; then
	named=(--named "${INPUT_WHITELIST}")
fi

matrix_json="$(
	run_meta_cli -m cli.meta.ci.matrix "${named[@]}" \
		--index "${INFINITO_CI_CHUNK:?INFINITO_CI_CHUNK must be set to the chunk index to emit}" \
		--sweep "${INFINITO_CI_SWEEP}" \
		--offset "${INFINITO_CI_OFFSET}" \
		--modes "${INFINITO_MODES}" \
		--whitelist "${INFINITO_WHITELIST}" \
		--priority "${INFINITO_PRIORITY}" \
		--lifecycles "${INFINITO_LIFECYCLES}" \
		--network "${INFINITO_NETWORK}" \
		--migration "${INFINITO_MIGRATION}" \
		--distros "${INFINITO_DISTROS}" \
		--filesystem "${INFINITO_DOCKER_FILESYSTEM_ALLOWED}" \
		--architectures "${INFINITO_ARCHITECTURES}" \
		--agents-bundle "${INFINITO_CI_AGENTS_BUNDLE}"
)"

if [[ -n "${GITHUB_ACTIONS:-}" && -z "${ACT:-}" ]]; then
	required_storage="${INFINITO_REQUIRED_STORAGE}"

	mapfile -t roles < <(printf '%s\n' "${matrix_json}" | jq -r '.[].apps' | sort -u)
	if [[ "${#roles[@]}" -gt 0 ]]; then
		run_meta_cli \
			-m cli.meta.roles.applications.sufficient_storage \
			--roles "${roles[@]}" \
			--required-storage "${required_storage}" \
			--warnings \
			--format json \
			>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

		kept_roles="$(
			run_meta_cli \
				-m cli.meta.roles.applications.sufficient_storage \
				--roles "${roles[@]}" \
				--required-storage "${required_storage}" \
				--format json |
				json_compact_array
		)"

		matrix_json="$(
			printf '%s' "${matrix_json}" |
				jq -c --argjson keep "${kept_roles}" \
					'map(select(.apps as $a | $keep | index($a) != null))'
		)"
	fi
fi

printf '%s\n' "${matrix_json}" | json_compact_array
