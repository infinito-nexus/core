#!/bin/sh
# Param: $1 directory holding the Matomo release the image ships.
# Param: $2 directory holding the Matomo installation of the data volume.
# Param: $3 owner the installation's files get, as user:group. Only root can give files away.
# Output: "current <version>" when $2 already runs the release of $1, else "upgraded <old> <new>" once the release replaced the code in $2.
set -eu

source_dir="$1"
target_dir="$2"
owner="$3"

release_of() {
	sed -n "s/^[[:space:]]*\(public[[:space:]]\{1,\}\)\{0,1\}const VERSION = '\([^']*\)';.*/\2/p" "$1/core/Version.php"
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

prune_gone_files() {
	[ -d "${target_dir}/$1" ] || return 0
	(cd "${target_dir}/$1" && find . -mindepth 1 -depth) | while IFS= read -r path; do
		if [ ! -e "${source_dir}/$1/${path}" ] && [ ! -L "${source_dir}/$1/${path}" ]; then
			rm -rf "${target_dir:?}/$1/${path}"
		fi
	done
}

marker="${target_dir}/.release-upgrade.gitkeep"
# Exception: first_start.sh holds this lock while it copies the release into the same volume.
record="${target_dir}/.release-copy.gitkeep"
if [ -L "${record}" ] || { [ -e "${record}" ] && [ ! -f "${record}" ]; }; then
	rm -f "${record}"
fi
exec 9>>"${record}"
flock 9

shipped="$(release_of "${source_dir}")"
if [ -s "${marker}" ]; then
	installed="$(cat "${marker}")"
else
	installed="$(release_of "${target_dir}")"
fi
if [ -z "${shipped}" ] || [ -z "${installed}" ]; then
	echo "No Matomo release declared in ${source_dir} (${shipped:-none}) or ${target_dir} (${installed:-none})." >&2
	exit 1
fi

if [ "${installed}" = "${shipped}" ]; then
	if [ ! -s "${marker}" ]; then
		echo "current ${installed}"
		exit 0
	fi
elif [ "$(printf '%s\n%s\n' "${installed}" "${shipped}" | sort -V | head -n 1)" = "${shipped}" ]; then
	echo "The data volume runs Matomo ${installed}, newer than the ${shipped} this image ships; refusing to replace it." >&2
	exit 1
fi

# Exception: cp fails where one side has a directory and the other has none, and once the marker is written every later start would fail there too.
clashes="$(
	{
		(cd "${source_dir}" && find . -type d -printf '%P is no directory\0' -o -printf '%P is a directory\0')
		(cd "${target_dir}" && find . -type d -printf '%P is a directory\0' -o -printf '%P is no directory\0')
	} | sort -z | uniq -dz | tr '\0' '\n'
)"
if [ -n "${clashes}" ]; then
	echo "The release cannot replace these paths in ${target_dir}, so the upgrade does not start: ${clashes}" >&2
	exit 1
fi
if [ ! -s "${marker}" ]; then
	rm -f "${marker}"
	echo "${installed}" >"${marker}"
	sync "${marker}"
fi
copy_release_without_version "${source_dir}" "${target_dir}"
{
	printf '%s\n' core libs vendor node_modules
	(cd "${source_dir}" && find plugins -mindepth 1 -maxdepth 1 -type d)
} | while IFS= read -r tree; do
	prune_gone_files "${tree}"
done
if may_change "${target_dir}"; then
	chown -R "${owner}" "${target_dir}"
fi
sync -f "${target_dir}"
publish_version_after_its_updates "${source_dir}" "${target_dir}"
rm -f "${marker}"
echo "upgraded ${installed} ${shipped}"
