#!/usr/bin/env bash
# shellcheck shell=bash
# Param passledger_observe: empty prints the proposed covers: lines, check
#   fails on a read outside a test's declared inputs, write writes the
#   proposals into the test files.
# Param test_paths: optional files or directories limiting the suite.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../../.." && pwd)"

cd "${REPO_ROOT}"

bash scripts/install/dev-extras.sh

mode=()
case "${passledger_observe:-}" in
"") ;;
check | write) mode=("--${passledger_observe}") ;;
*)
	printf 'ERROR test-observe-unit: passledger_observe must be empty, check or write, not %s\n' "${passledger_observe}" >&2
	exit 2
	;;
esac

read -r -a paths <<<"${test_paths:-}"

# shellcheck source=scripts/tests/ledger/lib.sh
source scripts/tests/ledger/lib.sh # nocheck: coding.shell-lint -- SC1091 only: Quality runs shellcheck without -x
_infinito_test_ledger observe --suite unit "${mode[@]}" "${paths[@]}"
