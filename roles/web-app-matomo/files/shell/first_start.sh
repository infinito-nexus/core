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

may_change() {
	[ "$(id -u)" = 0 ] || [ "$(id -u)" = "$(stat -c %u "$1")" ]
}

copy_release_without_version() {
	test ! -L "$2/core"
	if may_change "$2"; then
		chmod --reference="$1" "$2"
	fi
	mkdir -p "$2/core"
	find "$1" -mindepth 1 -maxdepth 1 ! -name core -exec cp -a --remove-destination -t "$2" {} +
	find "$1/core" -mindepth 1 -maxdepth 1 ! -name Version.php -exec cp -a --remove-destination -t "$2/core" {} +
}

publish_version_after_its_updates() {
	cp -a --remove-destination "$1/core/Version.php" "$2/core/Version.php.new"
	chown "${owner}" "$2/core/Version.php.new"
	mv -fT "$2/core/Version.php.new" "$2/core/Version.php"
	sync -f "$2"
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
		copy_release_without_version "${release_dir}" .
		if may_change .; then
			chown -R "${owner}" .
		fi
		sync -f .
		publish_version_after_its_updates "${release_dir}" .
		echo complete >&9
	fi
	exec 9>&-
fi

exec "$@"
