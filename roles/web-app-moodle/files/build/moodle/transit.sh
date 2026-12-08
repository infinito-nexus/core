#!/bin/bash
set -euo pipefail

: "${MOODLE_CODE_DIR:?required}"
: "${MOODLE_DATA_DIR:?required}"
: "${MOODLE_RELEASE:?required}"
: "${MOODLE_RELEASE_LIB:?required}"
: "${MOODLE_TRANSIT_DIR:?required}"
: "${MOODLE_UPGRADE_PATH:?required}"
: "${MOODLE_CLI_RELPATH:?required}"
: "${MOODLE_SITE_RELEASE_SCRIPT:?required}"

# shellcheck source=roles/web-app-moodle/files/build/moodle/release.sh
. "${MOODLE_RELEASE_LIB}"

declared="$(php "${MOODLE_SITE_RELEASE_SCRIPT}")"
if [ -z "${declared}" ]; then
  if [ -n "$(find "${MOODLE_DATA_DIR}/filedir" -mindepth 1 -print -quit 2>/dev/null)" ]; then
    echo "The database holds no Moodle site, but ${MOODLE_DATA_DIR}/filedir holds the files of one; refusing to install a new site over them. Restore the site's database, or empty the data volume to start a new site." >&2
    exit 1
  fi
  echo "The database holds no Moodle site yet; nothing to pass through." >&2
  if [ -n "${MOODLE_OBJECTFS_READY_FILE:-}" ]; then
    rm -f "${MOODLE_OBJECTFS_READY_FILE}"
  fi
  exit 0
fi
site="$(moodle_normalize_release "${declared}")"
pinned="$(moodle_normalize_release "${MOODLE_RELEASE}")"

if ! moodle_release_at_least "${pinned}" "${site}"; then
  echo "The database holds Moodle ${site}, this image ships the older ${MOODLE_RELEASE}; refusing to downgrade it." >&2
  exit 1
fi
if [ "${site}" = "${pinned}" ]; then
  exit 0
fi
if ! next="$(moodle_next_release "${site}" "${MOODLE_UPGRADE_PATH}")"; then
  echo "The database holds Moodle ${site}, older than every release this image upgrades from ($(tr '\n' ';' < "${MOODLE_UPGRADE_PATH}") as release and oldest source); upgrade it to one of those sources first." >&2
  exit 1
fi
if [ "${next}" = "${pinned}" ]; then
  exit 0
fi

stage="$(mktemp -d)"
trap 'rm -rf "${stage}"' EXIT
tar -xzf "${MOODLE_TRANSIT_DIR}/${next}.tar.gz" --strip-components=1 -C "${stage}"
cp "${MOODLE_CODE_DIR}/config.php" "${stage}/config.php"
echo "Moodle ${MOODLE_RELEASE} upgrades no site older than its minimum source, and the database holds ${site}; passing through ${next} first." >&2
MOODLE_OBJECTFS_ENABLED=false php "${stage}/${MOODLE_CLI_RELPATH}/upgrade.php" --non-interactive
echo "Moodle database upgraded from ${site} to ${next}."
