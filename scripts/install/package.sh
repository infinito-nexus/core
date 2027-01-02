#!/usr/bin/env bash
# Usage: package.sh [refresh]
#   refresh              rebuild and install the meta package alone, where an earlier run without the
#                        argument installed its dependencies; no package index is loaded
#   PACKAGE_INSTALL_FROM Debian family: install this built package instead of building one
#   PACKAGE_BUILD_ONLY   Debian family: 1 prints the path of the built package and installs nothing
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
# shellcheck source=/dev/null
source <(grep -E '^INFINITO_DOCKER_CLI_INSTALL_SCRIPT=' "${REPO_ROOT}/default.env")
if [[ ! -v INFINITO_PACKAGE_WORK_DIR ]]; then
	# shellcheck source=/dev/null
	source <(grep -E '^INFINITO_PACKAGE_WORK_DIR=' "${REPO_ROOT}/default.env")
fi
DOCKER_CLI_INSTALLER="${REPO_ROOT}/${INFINITO_DOCKER_CLI_INSTALL_SCRIPT:?}"
WORK_DIR="${INFINITO_PACKAGE_WORK_DIR:?}"
ARCH_BUILDER=pkgbuild
REFRESH=no

bootstrap_docker_repo() {
	if [[ ! -f "${DOCKER_CLI_INSTALLER}" ]]; then
		echo "[pkg] ERROR: missing docker CLI installer helper at ${DOCKER_CLI_INSTALLER}" >&2
		exit 1
	fi

	echo "[pkg] Bootstrapping Docker package repository metadata..."
	bash "${DOCKER_CLI_INSTALLER}" --repo-only
}

prepare_arch() {
	echo "[arch] Initializing pacman keyring..."
	pacman-key --init
	pacman-key --populate archlinux
	pacman-key --populate manjaro 2>/dev/null || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

	echo "[arch] Installing build toolchain..."
	pacman -Syu --noconfirm --needed base-devel sudo tar

	if ! id "${ARCH_BUILDER}" >/dev/null 2>&1; then
		echo "[arch] Creating build user '${ARCH_BUILDER}'..."
		useradd -m -s /bin/bash "${ARCH_BUILDER}"
	fi

	install -d -m 0755 /etc/sudoers.d
	printf '%s ALL=(ALL) NOPASSWD: /usr/bin/pacman\n' "${ARCH_BUILDER}" >/etc/sudoers.d/99-"${ARCH_BUILDER}"-pacman
	chmod 0440 /etc/sudoers.d/99-"${ARCH_BUILDER}"-pacman
}

build_and_install_arch() {
	local build_root="${WORK_DIR}/infinito-nexus-arch-build"
	local pkg_dir="${build_root}/packaging/arch"
	local pkg_path=""

	if [[ "${REFRESH}" == no ]]; then
		prepare_arch
	fi

	echo "[arch] Preparing build workspace ${build_root}..."
	bash "${SCRIPT_DIR}/stage.sh" "${REPO_ROOT}" "${build_root}" '.git' '.venv' '__pycache__'

	chown -R "${ARCH_BUILDER}:${ARCH_BUILDER}" "${build_root}"

	echo "[arch] Building package via makepkg..."
	su "${ARCH_BUILDER}" -c "cd '${pkg_dir}' && makepkg --syncdeps --noconfirm --cleanbuild"

	pkg_path="$(find "${pkg_dir}" -maxdepth 1 -type f -name 'infinito-nexus-*.pkg.tar.*' | head -n1)"
	if [[ -z "${pkg_path}" ]]; then
		echo "[arch] ERROR: built package not found" >&2
		exit 1
	fi

	echo "[arch] Installing ${pkg_path}..."
	pacman -U --noconfirm "${pkg_path}"
}

build_and_install_debian_like() {
	local build_root="${WORK_DIR}/infinito-nexus-debian-build"
	local deb_path=""

	export DEBIAN_FRONTEND=noninteractive

	if [[ -n "${PACKAGE_INSTALL_FROM:-}" ]]; then
		echo "[debian] Installing pre-built ${PACKAGE_INSTALL_FROM}..."
		apt-get update
		bootstrap_docker_repo
		dpkg -i "${PACKAGE_INSTALL_FROM}" || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
		apt-get install -f -y
		rm -rf /var/lib/apt/lists/*
		return 0
	fi

	if [[ "${REFRESH}" == no ]]; then
		echo "[debian] Installing build toolchain..."
		apt-get update
		apt-get install -y --no-install-recommends \
			build-essential \
			debhelper \
			dpkg-dev \
			tar
	fi

	echo "[debian] Preparing build workspace ${build_root}..."
	find "${WORK_DIR}" -maxdepth 1 -type f -name 'infinito-nexus_*' -delete
	bash "${SCRIPT_DIR}/stage.sh" "${REPO_ROOT}" "${build_root}" 'packaging/debian' '.git'
	mkdir -p "${build_root}/debian"
	cp -a "${REPO_ROOT}/packaging/debian/." "${build_root}/debian/"

	echo "[debian] Building package via dpkg-buildpackage..."
	(
		cd "${build_root}"
		dpkg-buildpackage -us -uc -b
	)

	deb_path="$(find "${WORK_DIR}" -maxdepth 1 -type f -name 'infinito-nexus_*.deb' | head -n1)"
	if [[ -z "${deb_path}" ]]; then
		echo "[debian] ERROR: built package not found" >&2
		exit 1
	fi

	if [[ "${PACKAGE_BUILD_ONLY:-0}" == "1" ]]; then
		echo "${deb_path}"
		return 0
	fi

	echo "[debian] Installing ${deb_path}..."
	if [[ "${REFRESH}" == yes ]]; then
		dpkg -i "${deb_path}"
		return 0
	fi
	bootstrap_docker_repo
	apt-get install -y "${deb_path}"
	rm -rf /var/lib/apt/lists/*
}

build_and_install_rpm_like() {
	local pm="$1"
	local build_root="${WORK_DIR}/infinito-nexus-fedora-build"
	local topdir="${build_root}/rpmbuild"
	local rpm_path=""

	if [[ "${REFRESH}" == no ]]; then
		echo "[rpm] Installing build toolchain via ${pm}..."
		"${pm}" -y install rpm-build rsync
	fi

	echo "[rpm] Preparing rpmbuild tree in ${topdir}..."
	rm -rf "${build_root}"
	mkdir -p "${topdir}"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
	cp "${REPO_ROOT}/packaging/fedora/infinito-nexus.spec" "${topdir}/SPECS/"

	echo "[rpm] Building package via rpmbuild..."
	rpmbuild \
		--define "_topdir ${topdir}" \
		-bb "${topdir}/SPECS/infinito-nexus.spec"

	rpm_path="$(find "${topdir}/RPMS" -type f -name 'infinito-nexus-*.rpm' | head -n1)"
	if [[ -z "${rpm_path}" ]]; then
		echo "[rpm] ERROR: built package not found" >&2
		exit 1
	fi

	if [[ "${REFRESH}" == yes ]]; then
		echo "[rpm] Installing ${rpm_path} via rpm..."
		rpm -U "${rpm_path}"
		return 0
	fi
	echo "[rpm] Installing ${rpm_path} via ${pm}..."
	bootstrap_docker_repo
	"${pm}" -y install "${rpm_path}"
	"${pm}" -y clean all || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
}

main() {
	case "$#:${1:-}" in
	0:) ;;
	1:refresh) REFRESH=yes ;;
	*)
		echo "usage: package.sh [refresh]" >&2
		exit 2
		;;
	esac

	if command -v pacman >/dev/null 2>&1; then
		build_and_install_arch
	elif command -v apt-get >/dev/null 2>&1; then
		build_and_install_debian_like
	elif command -v dnf >/dev/null 2>&1; then
		build_and_install_rpm_like dnf
	elif command -v yum >/dev/null 2>&1; then
		build_and_install_rpm_like yum
	else
		echo "Unsupported package manager for package build/install" >&2
		exit 1
	fi
}

main "$@"
