#!/bin/sh
# Exception: matomo.php and core/Version.php are no proof of a finished copy, because a copy writes them long before its last file; only the record and the marker below tell a whole release from a half one.
# Param: MATOMO_RELEASE_DIR directory holding the Matomo release the image ships.
# Param: MATOMO_RUNTIME_OWNER owner the copied files get, as user:group.
# Param: $1... entrypoint of the stock image and the command it serves with, run in the web root.
set -eu

release_dir="${MATOMO_RELEASE_DIR:?}"
owner="${MATOMO_RUNTIME_OWNER:?}"
# Exception: Matomo's file integrity check reports a file with any other ending as unexpected.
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

if ! is_whole; then
	# Exception: a missing record is no reason to remove it, because another replica may create and lock it in between.
	if [ -L "${record}" ] || { [ -e "${record}" ] && [ ! -f "${record}" ]; }; then
		rm -f "${record}"
	fi
	exec 9>>"${record}"
	flock 9
	if ! is_whole; then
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
