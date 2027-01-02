#!/usr/bin/env bash
set -euo pipefail

# Argv: <distro> [<distro> ...]  (falls back to INFINITO_DISTROS)
# Param IMAGE_TAG: each pushed image gets <IMAGE_TAG>-<architecture> at once,
#   which the installations of that distro and architecture wait for.
# Param IMAGE_ARCH: the architecture of the build runner.

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "${script_dir}/../.." && pwd)"

distros=("$@")
if ((${#distros[@]} == 0)); then
	: "${INFINITO_DISTROS:?Missing INFINITO_DISTROS and no distro arguments}"
	read -r -a distros <<<"${INFINITO_DISTROS}"
fi

: "${IMAGE_TAG:?Missing IMAGE_TAG}"
: "${IMAGE_ARCH:?Missing IMAGE_ARCH}"

log_dir="${BUILD_LOG_DIR:-${repo_root}/build/image-logs}"
mkdir -p "${log_dir}"

stamp() {
	local distro="$1"
	local line
	while IFS= read -r line; do
		printf '[%s][%(%H:%M:%S)T] %s\n' "${distro}" -1 "${line}"
	done
}

push_and_tag() {
	local distro="$1"
	MATRIX_DISTRO="${distro}" bash "${script_dir}/push.sh" || return 1
	IMAGE_TAG="${IMAGE_TAG}-${IMAGE_ARCH}" IMAGE_ARCHITECTURES="${IMAGE_ARCH}" \
		bash "${script_dir}/manifest_all.sh" "${distro}" && return
	rm -f "${IMAGE_DIGEST_DIR:?}/${distro}.${IMAGE_ARCH}"
	return 1
}

# shellcheck source=scripts/meta/env/load.sh
source "${repo_root}/scripts/meta/env/load.sh"

echo "🏗️  Building ${#distros[@]} image(s) concurrently: ${distros[*]}"
echo "    Logs: ${log_dir}"

gap_prev=1
gap=2

pids=()
started=0
for distro in "${distros[@]}"; do
	if ((started > 0)); then
		sleep "${gap}"
		gap_next=$((gap_prev + gap))
		gap_prev="${gap}"
		gap="${gap_next}"
	fi

	(
		set -o pipefail
		push_and_tag "${distro}" 2>&1 |
			stamp "${distro}" |
			tee "${log_dir}/${distro}.log"
	) &
	pids+=("$!")
	started=$((started + 1))
done

failed=()
index=0
for pid in "${pids[@]}"; do
	distro="${distros[${index}]}"
	if wait "${pid}"; then
		echo "✅ ${distro}"
	else
		echo "❌ ${distro}"
		failed+=("${distro}")
	fi
	index=$((index + 1))
done

if ((${#failed[@]} > 0)); then
	echo "❌ Failed distros: ${failed[*]}"
	exit 1
fi

echo "🎉 All ${#distros[@]} image(s) built and pushed"
