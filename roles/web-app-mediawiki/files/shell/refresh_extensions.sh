#!/usr/bin/env bash
# Usage: refresh_extensions.sh HTML_DIR VOLUME_DIR MARKER UPDATED
#   HTML_DIR    MediaWiki installation directory of the image
#   VOLUME_DIR  mount point of the extensions volume, outside HTML_DIR so the image's HTML_DIR/extensions stays visible
#   MARKER      file name inside VOLUME_DIR that records the MediaWiki version of its content
#   UPDATED     file name inside VOLUME_DIR that records the version whose database update succeeded
#
# Env: MEDIAWIKI_VERSION, set by the official MediaWiki image.
# Prints one status line:
#   CURRENT:<version>             the volume records the image's version
#   ADOPTED:<version>             no record, but the bundled extensions match the image
#   REFRESHED:<recorded>-><version>  the volume content was replaced by the image's extensions
# followed by UPDATE_PENDING:<version> while UPDATED records another version or none.
# Exits 3 after printing REFUSED when the volume records a newer version than the image.
set -euo pipefail

HTML_DIR="$1"
VOLUME_DIR="$2"
MARKER="${VOLUME_DIR}/$3"
UPDATED="${VOLUME_DIR}/$4"
VERSION="${MEDIAWIKI_VERSION:?MEDIAWIKI_VERSION must be set by the MediaWiki image}"
BUNDLED="${HTML_DIR}/extensions"

report() {
	echo "$1"
	if [[ ! -f "${UPDATED}" ]] || [[ "$(<"${UPDATED}")" != "${VERSION}" ]]; then
		echo "UPDATE_PENDING:${VERSION}"
	fi
}

matches_image() {
	local manifest found=0
	for manifest in "${BUNDLED}"/*/extension.json; do
		[[ -f "${manifest}" ]] || continue
		found=1
		cmp -s "${manifest}" "${VOLUME_DIR}/${manifest#"${BUNDLED}/"}" || return 1
	done
	[[ "${found}" -eq 1 ]]
}

recorded=""
if [[ -f "${MARKER}" ]]; then
	recorded="$(<"${MARKER}")"
fi

if [[ "${recorded}" == "${VERSION}" ]]; then
	report "CURRENT:${VERSION}"
	exit 0
fi

if [[ -n "${recorded}" ]] && [[ "$(printf '%s\n%s\n' "${recorded}" "${VERSION}" | sort -V | tail -n 1)" == "${recorded}" ]]; then
	echo "REFUSED: the extensions volume holds MediaWiki ${recorded}, newer than the image's ${VERSION}"
	exit 3
fi

if [[ -z "${recorded}" ]] && matches_image; then
	printf '%s\n' "${VERSION}" >"${MARKER}"
	report "ADOPTED:${VERSION}"
	exit 0
fi

find "${VOLUME_DIR}" -mindepth 1 -delete
find "${BUNDLED}" -mindepth 1 -maxdepth 1 -exec cp -a -t "${VOLUME_DIR}" {} +
printf '%s\n' "${VERSION}" >"${MARKER}"
report "REFRESHED:${recorded:-none}->${VERSION}"
