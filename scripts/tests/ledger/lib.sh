#!/usr/bin/env bash
# shellcheck shell=bash
#
# Sourced. Test selection through passledger (ADR 0004): a suite runs only the
# test files whose fingerprint has no pass in the ledger.
# Param INFINITO_TEST_LEDGER: true selects through the ledger; GitHub Actions
#   and act always run every test.
# Param INFINITO_TEST_LEDGER_DIR: directory of ledger.sqlite3, mounted into the
#   shared test runner; while it is missing every test runs.
# Param infinito_test_ledger_local: true outside GitHub Actions and act, where
#   the shared test runner mounts INFINITO_TEST_LEDGER_DIR.
# Param infinito_test_ledger_select <suite> <list file> [path...]: writes the
#   test files to run to <list file>, one per line; returns non-zero when the
#   ledger is off or the suite is not configured, and the caller runs all.
# Param infinito_test_ledger_record <suite> <junit report>: records a pass for
#   every all-green test file of the report; a report not newer than the plan
#   is a leftover of an earlier run and records nothing.
# Param infinito_test_ledger_exec <suite> <junit report> [scope...] -- <command...>:
#   runs <command> with the selected test files of <scope> appended, records
#   the report and exits with the command's status; with the ledger off it
#   execs <command> with <scope> appended.

infinito_test_ledger_local() {
	[[ "${INFINITO_RUNNING_ON_GITHUB:?source scripts/meta/env/load.sh}" != "true" ]] &&
		[[ "${INFINITO_RUNNING_ON_ACT:?source scripts/meta/env/load.sh}" != "true" ]]
}

infinito_test_ledger_on() {
	[[ "${INFINITO_TEST_LEDGER:?source scripts/meta/env/load.sh}" == "true" ]] &&
		infinito_test_ledger_local &&
		[[ -d "${INFINITO_TEST_LEDGER_DIR:?source scripts/meta/env/load.sh}" ]]
}

_infinito_test_ledger() {
	PASSLEDGER_DB="${INFINITO_TEST_LEDGER_DIR}/ledger.sqlite3" \
		GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' \
		"${PYTHON:?source scripts/meta/env/load.sh}" -m passledger "$@"
}

infinito_test_ledger_select() {
	local suite="$1" list="$2" plan="build/passledger/$1.json"
	shift 2
	rm -f "${plan}"
	infinito_test_ledger_on || return 1
	bash scripts/install/dev-extras.sh
	mkdir -p build/passledger
	_infinito_test_ledger select --suite "${suite}" --plan "${plan}" "$@" >"${list}" || {
		rm -f "${plan}"
		return 1
	}
}

infinito_test_ledger_record() {
	local suite="$1" report="$2" plan="build/passledger/$1.json"
	infinito_test_ledger_on && [[ -f "${plan}" && "${report}" -nt "${plan}" ]] || return 0
	_infinito_test_ledger record --suite "${suite}" --plan "${plan}" "${report}" ||
		echo "passledger: recording ${report} failed; the next run selects these tests again" >&2
}

infinito_test_ledger_exec() {
	local suite="$1" report="$2" list="build/passledger/$1.txt" status=0
	local -a scope=() tests=()
	shift 2
	while (($#)) && [[ "$1" != "--" ]]; do
		scope+=("$1")
		shift
	done
	shift
	if ! infinito_test_ledger_select "${suite}" "${list}" "${scope[@]}"; then
		exec "$@" "${scope[@]}"
	fi
	mapfile -t tests <"${list}"
	if ((${#tests[@]} == 0)); then
		echo "passledger: every ${suite} test passed on its current inputs; nothing to run"
		exit 0
	fi
	"$@" "${tests[@]}" || status=$?
	infinito_test_ledger_record "${suite}" "${report}"
	exit "${status}"
}
