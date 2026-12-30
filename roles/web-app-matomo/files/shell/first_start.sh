#!/bin/sh
# Param: MATOMO_RELEASE_DIR directory holding the Matomo release the image ships.
# Param: MATOMO_RUNTIME_OWNER owner the copied files get, as user:group.
# Param: $1... entrypoint of the stock image and the command it serves with, run in the web root.
set -eu

release_dir="${MATOMO_RELEASE_DIR:?}"
owner="${MATOMO_RUNTIME_OWNER:?}"
record=".release-copy.gitkeep"
upgrade=".release-upgrade.gitkeep"

is_whole() {
	if [ ! -e matomo.php ] || [ -s "${upgrade}" ]; then
		return 1
	elif [ -s "${record}" ]; then
		[ "$(tail -n 1 "${record}")" = complete ]
	else
		[ -e config/config.ini.php ]
	fi
}

refuse_older_release() {
	[ -s "${upgrade}" ] || return 0
	replaced="$(cat "${upgrade}")"
	shipped="$(sed -n "s/^[[:space:]]*\(public[[:space:]]\{1,\}\)\{0,1\}const VERSION = '\([^']*\)';.*/\2/p" "${release_dir}/core/Version.php")"
	if [ -z "${shipped}" ] || [ "$(printf '%s\n%s\n' "${replaced}" "${shipped}" | sort -V | tail -n 1)" != "${shipped}" ]; then
		echo "An upgrade from Matomo ${replaced} was cut short, and this image ships ${shipped:-no release}; refusing to copy an older release over it." >&2
		exit 1
	fi
}

if ! is_whole; then
	if [ -L "${record}" ] || { [ -e "${record}" ] && [ ! -f "${record}" ]; }; then
		rm -f "${record}"
	fi
	exec 9>>"${record}"
	flock 9
	if ! is_whole; then
		refuse_older_release
		echo "Copying the whole Matomo release into $(pwd)." >&2
		echo copying >&9
		sync "${record}"
		cp -a --remove-destination "${release_dir}/." .
		chown -R "${owner}" .
		sync -f .
		echo complete >&9
	fi
	exec 9>&-
fi

exec "$@"
