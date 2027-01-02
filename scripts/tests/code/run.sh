#!/usr/bin/env bash
# Runs the test suite picked by INFINITO_TEST_TYPE / INFINITO_TEST_PATTERN:
# parallel via pytest-xdist when pytest and xdist are importable, serial
# unittest discover otherwise. Invoked either directly on the host or
# inside the infinito compose container by scripts/tests/code/wrapper.sh
# -- the body is identical for both runners.
#
# Param test_paths: optional space-separated test files run instead of the
#                   whole suite directory (make lint-file, make lint-role).
# Param test_part: optional <number>/<count>, one part of the suite's test
#                  files (utils/tests/parts.py); test_paths wins.
# Param pytest_workers: optional pytest-xdist worker count (make test-session);
#                       empty means one worker per CPU.
set -euo pipefail

_run_sh_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/meta/env/load.sh
source "${_run_sh_dir}/../../meta/env/load.sh"
unset _run_sh_dir

: "${INFINITO_TEST_PATTERN:?INFINITO_TEST_PATTERN must be set}"
: "${INFINITO_TEST_TYPE:?INFINITO_TEST_TYPE must be set}" # nocheck: makefile-supplied

echo "PWD=$(pwd)"
echo "PYTHON=${PYTHON:-<unset>}"

if [ -n "${PYTHON:-}" ]; then
	PATH="$(dirname "$PYTHON"):$PATH"
	export PATH
fi

make setup
bash "$(dirname "${BASH_SOURCE[0]}")/../../install/dev-extras.sh" || echo "dev extras install failed; running serial" >&2
_suite_dir="tests/${INFINITO_TEST_TYPE}"                     # nocheck: makefile-supplied
_junit_report="build/test-reports/${INFINITO_TEST_TYPE}.xml" # nocheck: makefile-supplied
_scope=()
if [ -n "${test_paths:-}" ]; then
	read -r -a _targets <<<"${test_paths}"
	_scope=("${_targets[@]}")
elif [ -n "${test_part:-}" ]; then
	_part_list="build/test-parts/${INFINITO_TEST_TYPE}.txt" # nocheck: makefile-supplied
	mkdir -p build/test-parts
	"${PYTHON}" -m utils.tests.parts "${INFINITO_TEST_TYPE}" "${test_part}" >"${_part_list}" # nocheck: makefile-supplied
	mapfile -t _targets <"${_part_list}"
	_scope=("${_targets[@]}")
else
	shopt -s nullglob
	_targets=("${_suite_dir}" roles/*/tests/"${INFINITO_TEST_TYPE}"/python) # nocheck: makefile-supplied
	shopt -u nullglob
fi
# shellcheck source=scripts/tests/ledger/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/../ledger/lib.sh"
_ledger_list="build/passledger/${INFINITO_TEST_TYPE}.txt"                                     # nocheck: makefile-supplied
if infinito_test_ledger_select "${INFINITO_TEST_TYPE}" "${_ledger_list}" "${_scope[@]}"; then # nocheck: makefile-supplied
	mapfile -t _targets <"${_ledger_list}"
	if ((${#_targets[@]} == 0)); then
		echo "passledger: every ${INFINITO_TEST_TYPE} test passed on its current inputs; nothing to run" # nocheck: makefile-supplied
		exit 0
	fi
fi
if "${PYTHON}" -c 'import pytest, xdist' >/dev/null 2>&1; then
	mkdir -p build/test-reports
	: "${INFINITO_WORKER_CPU:?INFINITO_WORKER_CPU must be set (provided by default.env via the env loader)}"
	if [[ "${INFINITO_RUNNING_ON_GITHUB}" == "true" ]]; then
		export PYTHONDONTWRITEBYTECODE=1
	else
		PYTHONPYCACHEPREFIX="${PWD}/build/pycache-$(id -u)/${INFINITO_TEST_TYPE}" # nocheck: makefile-supplied
		_scratch_root="$("${PYTHON}" -c 'import tempfile; print(tempfile.gettempdir())')"
		_scratch_root="${_scratch_root%/}"
		case "${PWD}/" in
		"${_scratch_root}/"*) ;;
		*) rm -rf "${PYTHONPYCACHEPREFIX:?}${_scratch_root:?}" ;;
		esac
		unset _scratch_root
		export PYTHONPYCACHEPREFIX
	fi
	_status=0
	"${PYTHON}" -m utils.tests.cpu_pin "${INFINITO_WORKER_CPU}" \
		"${PYTHON}" -m pytest "${_targets[@]}" -q -n "${pytest_workers:-auto}" --dist loadscope --no-loadscope-reorder -p utils.tests.pytest.passes -p utils.tests.pytest.longest_first -p no:cacheprovider \
		--import-mode=importlib \
		--junitxml="${_junit_report}" \
		-o consider_namespace_packages=true \
		-o "norecursedirs=.* *.egg dist node_modules venv" \
		-o python_functions= \
		-o "python_files=${INFINITO_TEST_PATTERN}" || _status=$?
	infinito_test_ledger_record "${INFINITO_TEST_TYPE}" "${_junit_report}" # nocheck: makefile-supplied
	exit "${_status}"
elif [ -n "${test_paths:-}" ]; then
	"${PYTHON}" -m unittest "${_targets[@]}"
else
	echo "pytest and pytest-xdist are required: role-local tests under roles/*/tests/ are no importable packages for unittest discover" >&2
	exit 1
fi
