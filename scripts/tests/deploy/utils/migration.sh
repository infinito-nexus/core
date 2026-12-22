#!/usr/bin/env bash
# shellcheck shell=bash
#
# Param:
#   INFINITO_MIGRATION_BASELINE  baseline release tag (vX.Y.Z); empty: not a migration row
#   RUNNER_TEMP                  directory the baseline checkout lands in
#   GITHUB_STEP_SUMMARY          optional; both passes append their outcome
#   variant                      the row's variant index, empty for a role declaring none
#   network                      optional node network mode of the row
#   disable                      optional disable tokens of the tree under test
#
# Exports (pass 1):
#   disable                      to the baseline deploy only: the tokens of the tree under test
#                                joined with those the baseline's own planner disables for the row
#   INFINITO_MIGRATION_BASELINE  unset when the baseline cannot serve the row's network: the caller
#                                then deploys the tree under test without migration
#
# Exports (pass 2):
#   INFINITO_DOMAIN              the domain pass 1 deployed the baseline on; .env is regenerated with it

_migration_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"

# Output: path of a self-contained clone of the baseline tag
migration_checkout() {
	local tag="${INFINITO_MIGRATION_BASELINE:?INFINITO_MIGRATION_BASELINE is required}"
	local dir="${RUNNER_TEMP:?RUNNER_TEMP is required}/infinito-baseline-${tag}"
	local origin
	if ! [[ "${tag}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
		echo "[ERROR] baseline '${tag}' is not a release tag vX.Y.Z" >&2
		return 2
	fi
	if ! git -C "${_migration_root}" rev-parse -q --verify "refs/tags/${tag}^{commit}" >/dev/null; then
		if ! git -C "${_migration_root}" fetch --no-tags --depth=1 origin "refs/tags/${tag}:refs/tags/${tag}" >&2; then
			echo "[ERROR] cannot fetch baseline tag ${tag} from origin" >&2
			return 1
		fi
	fi
	if [[ ! -d "${dir}" ]]; then
		if ! origin="$(git -C "${_migration_root}" remote get-url origin)" ||
			! git -C "${_migration_root}" clone --quiet --depth=1 --branch "${tag}" "file://${_migration_root}" "${dir}" >&2 ||
			! git -C "${dir}" remote set-url origin "${origin}" >&2; then
			echo "[ERROR] cannot check out baseline ${tag} into ${dir}" >&2
			return 1
		fi
	fi
	printf '%s\n' "${dir}"
}

# Param: $1 pass label, $2 outcome
_migration_summary() {
	[[ -n "${GITHUB_STEP_SUMMARY:-}" ]] || return 0
	# shellcheck disable=SC2016  # backticks are markdown, not expansion
	printf -- '- 🪜 `%s` %s: %s\n' "${INFINITO_MIGRATION_BASELINE}" "$1" "$2" >>"${GITHUB_STEP_SUMMARY}"
}

# Output: comma-separated names of the compat fixups the node image and the baseline checkout carry
_migration_compat() {
	local names
	names="$(bash "${_migration_root}/scripts/tests/deploy/utils/compat.sh" list)" || return
	names="${names//$'\n'/,}"
	printf '%s\n' "${names:-none}"
}

# Output: NUL-terminated KEY=VALUE pairs of the tree under test's default.env
_migration_defaults() {
	(cd "${_migration_root}" && "${PYTHON:?PYTHON is required; source scripts/meta/env/load.sh first}" -m cli.meta.env --defaults "${_migration_root}/default.env")
}

_migration_strip_defaults() {
	local pair key defaults
	defaults="$(mktemp)"
	if ! _migration_defaults >"${defaults}"; then
		rm -f "${defaults}"
		echo "[ERROR] cannot read the defaults of ${_migration_root}/default.env; they would override the baseline's own" >&2
		return 1
	fi
	while IFS= read -r -d '' pair; do
		key="${pair%%=*}"
		if [[ "${key}" == INFINITO_* && "${key}" != INFINITO_DISTRO && "${!key-}" == "${pair#*=}" ]]; then
			unset "${key}"
		fi
	done <"${defaults}"
	rm -f "${defaults}"
}

# Param: $1 baseline checkout root
# Param: $2.. command run from there in the baseline's own environment
_migration_in_baseline() {
	local dir="$1"
	shift
	(
		unset INFINITO_MIGRATION_BASELINE
		unset INFINITO_ENV_LOADED INFINITO_ENV_LOADED_FILE INFINITO_ENV_LOADED_MTIME INFINITO_ENV_LOADED_DISTRO
		# shellcheck source=/dev/null
		_migration_strip_defaults && cd "${dir}" && source scripts/meta/env/load.sh >&2 && "$@"
	)
}

# Param: $1 baseline checkout root
# Param: $2 app id of the row
# Output: the disable tokens the baseline's own planner deploys the row with
# Returns: 3 when the baseline cannot serve the row's network
_migration_planner() {
	"${PYTHON:?PYTHON is required; scripts/meta/env/load.sh of the baseline sets it}" -P \
		"${_migration_root}/cli/meta/ci/baseline_plan.py" \
		--root "$1" --app "$2" \
		--variant "${variant?variant is required, empty for a role declaring none}" \
		--network "${network:-}" --inherited "${disable:-}"
}

# Param: $1 app id of the row
# Param: $2.. the baseline's deploy command, run from the root of its checkout
migration_pass1() {
	local tag="${INFINITO_MIGRATION_BASELINE:?INFINITO_MIGRATION_BASELINE is required}"
	local app="${1:?migration_pass1 needs the app id of the row}"
	local dir compat planned rc=0
	shift
	compat="$(_migration_compat)" || return
	echo ">>> MIGRATION PASS 1: deploy the baseline ${tag} with its own tooling on the node image of the tree under test (compat fixups: ${compat})"
	dir="$(migration_checkout)" || rc=$?
	if ((rc == 0)); then
		bash "${_migration_root}/scripts/tests/deploy/utils/compat.sh" checkout "${dir}" || rc=$?
	fi
	if ((rc == 0)); then
		planned="$(_migration_in_baseline "${dir}" _migration_planner "${dir}" "${app}")" || rc=$?
		if ((rc == 3)); then
			echo "::warning title=Migration skipped (${tag})::the baseline ${tag} cannot serve ${app} on a '${network}' node; deploying the tree under test without migration"
			_migration_summary "pass 1: baseline deploy" "skipped (${app} not servable on '${network}' in ${tag})"
			unset INFINITO_MIGRATION_BASELINE
			return 0
		fi
	fi
	if ((rc == 0)); then
		echo ">>> MIGRATION PASS 1: disable for the baseline deploy: '${planned}' (tree under test: '${disable:-}')"
		(
			export disable="${planned}"
			_migration_in_baseline "${dir}" "$@"
		) || rc=$?
	fi
	if ((rc != 0)); then
		echo "::error title=Baseline deploy failed (${tag})::migration pass 1 failed: deploying the baseline release ${tag} with its own tooling exited rc=${rc}; the upgrade to the tree under test never ran" >&2
		_migration_summary "pass 1: baseline deploy" "failed (rc=${rc}, compat fixups: ${compat})"
		return "${rc}"
	fi
	_migration_summary "pass 1: baseline deploy" "passed (compat fixups: ${compat})"
}

# Output: the INFINITO_DOMAIN the .env of the baseline checkout resolved in pass 1
migration_domain() {
	local dir domain
	dir="$(migration_checkout)" || return
	domain="$(
		unset INFINITO_DOMAIN
		# shellcheck source=/dev/null
		. "${dir}/.env" >/dev/null
		printf '%s\n' "${INFINITO_DOMAIN:-}"
	)"
	if [[ -z "${domain}" ]]; then
		echo "[ERROR] ${dir}/.env names no INFINITO_DOMAIN; pass 2 would upgrade the stack under another domain than pass 1 deployed it on" >&2
		return 1
	fi
	printf '%s\n' "${domain}"
}

# Exception: pass 2 runs from another checkout than pass 1, so without this it mints new
# hidden-service keys and the onion address pass 1 published stops answering.
migration_carry_onion_identity() {
	local dir src dst
	dir="$(migration_checkout)" || return
	src="${dir}/.onion-identity"
	dst="${_migration_root}/.onion-identity"
	[[ -d "${src}" ]] || return 0
	echo ">>> MIGRATION PASS 2: carry the onion identity of the baseline checkout into the tree under test"
	rm -rf "${dst}" && cp -a "${src}" "${dst}"
}

# Param: $1.. the deploy command of the tree under test
migration_pass2() {
	local tag="${INFINITO_MIGRATION_BASELINE:?INFINITO_MIGRATION_BASELINE is required}"
	local domain rc=0
	domain="$(migration_domain)" || return
	echo ">>> MIGRATION PASS 2: upgrade the ${tag} stack on ${domain} to the tree under test"
	export INFINITO_DOMAIN="${domain}"
	migration_carry_onion_identity || rc=$?
	if ((rc == 0)); then
		make -C "${_migration_root}" dotenv || rc=$?
	fi
	if ((rc == 0)); then
		"$@" || rc=$?
	fi
	if ((rc != 0)); then
		echo "::error title=Upgrade deploy failed (from ${tag})::migration pass 2 failed: upgrading the stack the baseline ${tag} deployed to the tree under test exited rc=${rc}; the baseline deploy itself passed" >&2
		_migration_summary "pass 2: upgrade to HEAD" "failed (rc=${rc})"
		return "${rc}"
	fi
	_migration_summary "pass 2: upgrade to HEAD" "passed"
}
