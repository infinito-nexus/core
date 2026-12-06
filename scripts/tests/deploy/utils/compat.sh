#!/usr/bin/env bash
# Param: $1  list: print the name of every compat fixup, one per line
#            apply: run every compat fixup against the filesystem root in $2
# Param: $2  apply only: filesystem root to fix, "/" inside the image build
set -euo pipefail

COMPAT_FIXUPS=(
	arch-pacman-download-user
)

# Param: $1 filesystem root
# pacman 7 runs XferCommand as DownloadUser; a baseline before v17.0.0 points
# XferCommand at its curl downloader, which as alpm cannot write the sync db.
compat_arch_pacman_download_user() {
	local conf="${1%/}/etc/pacman.conf"
	[[ -f "${conf}" ]] || return 0
	grep -qxF DisableSandbox "${conf}" || return 0
	sed -i 's/^DownloadUser[[:space:]]*=/#DownloadUser =/' "${conf}"
}

case "${1:-}" in
list)
	printf '%s\n' "${COMPAT_FIXUPS[@]}"
	;;
apply)
	root="${2:?usage: compat.sh apply <root>}"
	for fixup in "${COMPAT_FIXUPS[@]}"; do
		echo "[compat] ${fixup}"
		"compat_${fixup//-/_}" "${root}"
	done
	;;
*)
	echo "usage: compat.sh list | compat.sh apply <root>" >&2
	exit 2
	;;
esac
