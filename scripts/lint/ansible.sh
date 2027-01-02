#!/usr/bin/env bash
# shellcheck shell=bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"

cd "${REPO_ROOT}"

ANSIBLE_LOCAL_TEMP="${TMPDIR:-/tmp}/infinito-ansible-local-tmp" # nocheck: posix TMPDIR convention
mkdir -p "${ANSIBLE_LOCAL_TEMP}"
export ANSIBLE_LOCAL_TEMP

ansible_args=(-i localhost -c local)
while IFS= read -r group_var_file; do
	ansible_args+=(-e "@${group_var_file}")
done < <(find group_vars/all -type f -name '*.yml' | sort)
ansible_args+=(playbook.yml --syntax-check)

ansible-playbook "${ansible_args[@]}"

if ! command -v ansible-lint >/dev/null 2>&1; then
	echo "ansible-lint not installed; skipping. Run 'make install-lint' first." >&2
	exit 0
fi

# shellcheck source=scripts/lint/diff/files.sh
source "${SCRIPT_DIR}/diff/files.sh"
# shellcheck source=scripts/lint/ansible/stamp.sh
source "${SCRIPT_DIR}/ansible/stamp.sh"

# Param: $@ arguments for ansible-lint
run_ansible_lint() {
	local lint shebang
	local -a interpreter=()
	lint="$(command -v ansible-lint)"
	IFS= read -r shebang <"${lint}" || [[ -n "${shebang}" ]]
	read -r -a interpreter <<<"${shebang#\#!}"
	if [[ "${shebang}" != '#!'*python* ]] || ! "${interpreter[@]}" -c 'import utils.lint.ansible_lint' 2>/dev/null; then
		echo "ansible-lint: started without utils/lint/ansible_lint.py, so with its original, slower file scans"
		ansible-lint "$@"
		return
	fi
	"${interpreter[@]}" -m utils.lint.ansible_lint "${lint}" "$@"
}

yaml_files=()
scope="all"
if lint_diff_active ansible; then
	mapfile -t yaml_files < <(lint_diff_files '\.ya?ml$' | ansible_lint_included)
	if [[ "${#yaml_files[@]}" -eq 0 ]]; then
		echo "ansible-lint: no changed YAML file; skipping"
		exit 0
	fi
	scope="diff"
fi

if ! current="$(ansible_lint_fingerprint "${scope}" "${yaml_files[@]}")"; then
	echo "ansible-lint: tool versions unreadable; linting without the ${ANSIBLE_LINT_STAMP} stamp"
	current=""
fi
if ansible_lint_stamp_matches "${current}"; then
	echo "ansible-lint: SKIPPED (${scope} run): no YAML file, plugin, configuration, collection or tool version changed since the last green run (${ANSIBLE_LINT_STAMP} ${current})"
	exit 0
fi

if [[ "${scope}" == "diff" ]]; then
	run_ansible_lint "${yaml_files[@]}"
else
	run_ansible_lint
	mapfile -t custom_roles < <(lint_custom_roles)
	if [[ "${#custom_roles[@]}" -gt 0 ]]; then
		run_ansible_lint "${custom_roles[@]}"
	fi
fi

ansible_lint_stamp_record "${current}"
