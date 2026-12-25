#!/usr/bin/env bash
# shellcheck shell=bash
#
# Runs the JavaScript unit suite through node:test, Node's built-in runner.
# Param test_timeout_ms: milliseconds one test may take.
# Param suite_timeout_s: seconds all test files may take together

set -euo pipefail

test_timeout_ms=60000
suite_timeout_s=300

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../../.." && pwd)"

cd "${REPO_ROOT}"

bash scripts/install/node.sh

suite="tests/unit/javascript"

mapfile -t tests < <(find "${suite}" roles -name '*.test.js' \( -path "${suite}/*" -o -path 'roles/*/tests/unit/javascript/*' \) | sort)

if ((${#tests[@]} == 0)); then
	printf 'ERROR test-unit-javascript: no JavaScript unit tests in %s or roles/*/tests/unit/javascript\n' "${suite}" >&2
	exit 1
fi

junit_report="build/test-reports/${INFINITO_TEST_TYPE:?INFINITO_TEST_TYPE must be set}.xml" # nocheck: makefile-supplied
mkdir -p build/test-reports

ledger_suite="${INFINITO_TEST_TYPE}" # nocheck: makefile-supplied

# shellcheck source=scripts/tests/ledger/lib.sh
source scripts/tests/ledger/lib.sh
infinito_test_ledger_exec "${ledger_suite}" "${junit_report}" "${tests[@]}" -- \
	timeout --foreground --verbose --kill-after=30 "${suite_timeout_s}" node --test \
	--test-timeout="${test_timeout_ms}" \
	--test-reporter=spec --test-reporter-destination=stdout \
	--test-reporter=junit --test-reporter-destination="${junit_report}"
