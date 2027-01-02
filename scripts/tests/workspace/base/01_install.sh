#!/usr/bin/env bash
# Install package prerequisites and repository dependencies.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/tests/workspace/utils/common.sh
source "${SCRIPT_DIR}/../utils/common.sh"

if command -v pacman >/dev/null; then
	echo "Letting pacman download through pacman_xfer.sh: a failed package comes from the next mirror, a failed signature is tried again."
	install -m 0755 "${REPO_ROOT}/roles/update/files/shell/pacman_xfer.sh" /usr/bin/pacman-xfer
	sed -i -e '/^XferCommand\s*=/d' -e 's|^\[options\]$|&\nXferCommand = /usr/bin/pacman-xfer %o %u next-mirror|' /etc/pacman.conf
	grep '^XferCommand = /usr/bin/pacman-xfer ' /etc/pacman.conf
fi

if [[ "${INFINITO_DISTRO:-}" == fedora ]]; then
	echo "Pointing dnf at the Fedora mirrors of meta/mirrors/fedora.txt: a mirror that fails or crawls gives way to the next."
	INFINITO_DNF_FEDORA_MIRRORS="$(cut -d' ' -f1 "${REPO_ROOT}/meta/mirrors/fedora.txt" | paste -sd ' ')" \
		bash "${REPO_ROOT}/scripts/install/dnf-mirrors.sh"
fi

# shellcheck source=/dev/null
source <(grep -E '^INFINITO_PACKAGE_INSTALL_SCRIPT=' "${REPO_ROOT}/default.env")
bash "${REPO_ROOT}/${INFINITO_PACKAGE_INSTALL_SCRIPT:?}"

echo "Installing Python tooling, Ansible collections, and all repository dependencies."
make install
