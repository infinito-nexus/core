#!/usr/bin/env bash
# Param: $1 folder that holds pyproject.toml and packaging/
# Param: $2 folder that receives both, equal for every release: version 0.0.0, no release history
set -euo pipefail

SRC="${1:?usage: neutral.sh SRC DEST}"
DEST="${2:?usage: neutral.sh SRC DEST}"
VERSION=0.0.0
RELEASED="Thu, 01 Jan 2026 00:00:00 +0000"
DEBIAN_CHANGELOG=packaging/debian/changelog
RPM_SPEC=packaging/fedora/infinito-nexus.spec

# Param: $1 file below DEST
# Param: $2 extended regular expression of the only line that may match
require_one_line() {
	local matches
	matches="$(sed -n -E "/$2/p" "${DEST}/$1" | wc -l)"
	if [[ "${matches}" -ne 1 ]]; then
		echo "[neutral] ERROR: $1 holds ${matches} lines like $2, expected 1" >&2
		exit 1
	fi
}

# Param: $1 file below DEST
# Param: $2 extended regular expression of what stands before the version
# Param: $3 what stands after the version
neutralize_version() {
	require_one_line "$1" "^$2[0-9][^\"]*$3\$"
	sed -i -E "s/^($2)[0-9][^\"]*($3)\$/\1${VERSION}\2/" "${DEST}/$1"
}

mkdir -p "${DEST}"
cp -R "${SRC}/pyproject.toml" "${SRC}/packaging" "${DEST}/"

neutralize_version pyproject.toml 'version = "' '"'
neutralize_version packaging/arch/PKGBUILD 'pkgver=' ''
neutralize_version "${RPM_SPEC}" 'Version:[[:space:]]+' ''

require_one_line "${RPM_SPEC}" '^%changelog$'
sed -i '/^%changelog$/q' "${DEST}/${RPM_SPEC}"

header="$(sed -n -E "1s/^([^ ]+) \([^)]+\) (.+)\$/\1 (${VERSION}-1) \2/p" "${SRC}/${DEBIAN_CHANGELOG}")"
trailer="$(sed -n -E "0,/^ -- /s/^( -- .+>)  .+\$/\1  ${RELEASED}/p" "${SRC}/${DEBIAN_CHANGELOG}")"
: "${header:?${DEBIAN_CHANGELOG} starts with no package version}"
: "${trailer:?${DEBIAN_CHANGELOG} names no maintainer}"
printf '%s\n\n  * No release.\n\n%s\n' "${header}" "${trailer}" >"${DEST}/${DEBIAN_CHANGELOG}"
