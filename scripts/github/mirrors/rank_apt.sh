#!/usr/bin/env bash
# Param GITHUB_ENV: file that gets both lists of meta/mirrors/, fastest first; the list of the runner itself is ranked in place.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
mirrors="${root}/scripts/install/apt-mirrors.sh"
runner_list="/etc/apt/apt-mirrors.txt"

# Param $1: name of the variable, $2: its list in meta/mirrors/
fastest_first() {
	local -a declared
	mapfile -t declared < <(cut -d' ' -f1 "${root}/meta/mirrors/$2")
	printf '%s=%s\n' "$1" "$(bash "${mirrors}" order "${declared[@]}" | paste -sd ' ')" >>"${GITHUB_ENV:?}"
}

fastest_first INFINITO_APT_UBUNTU_MIRRORS ubuntu.txt
fastest_first INFINITO_APT_UBUNTU_PORTS_MIRRORS ubuntu-ports.txt
if [[ -f "${runner_list}" ]]; then
	sudo bash "${mirrors}" rank "${runner_list}"
fi
