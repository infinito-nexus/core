#!/usr/bin/env bash
# shellcheck shell=bash
#
# Runs the Ruby unit suite through minitest, which scripts/install/ruby.sh provisions.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../../.." && pwd)"

cd "${REPO_ROOT}"

bash scripts/install/ruby.sh

mapfile -t tests < <(find tests roles -path '*tests/unit/ruby/*_test.rb' | sort)

if ((${#tests[@]} == 0)); then
	printf 'ERROR test-unit-ruby: no Ruby unit tests in tests/unit/ruby or roles/*/tests/unit/ruby\n' >&2
	exit 1
fi

ledger_suite="${INFINITO_TEST_TYPE:?INFINITO_TEST_TYPE must be set}" # nocheck: makefile-supplied
report="${REPO_ROOT}/build/test-reports/${ledger_suite}.xml"
export INFINITO_JUNIT_REPORT="${report}" # nocheck: minitest-junit-plugin-input

# shellcheck source=scripts/tests/ledger/lib.sh
source scripts/tests/ledger/lib.sh
infinito_test_ledger_exec "${ledger_suite}" "${report}" "${tests[@]}" -- \
	ruby -r"${REPO_ROOT}/tests/utils/minitest_junit.rb" \
	-e 'ARGV.each { |f| require File.expand_path(f) }'
