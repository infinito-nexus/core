#!/usr/bin/env bash
set -euo pipefail

: "${STALWART_TOOL_CHECK:?missing STALWART_TOOL_CHECK}"
if [[ "${STALWART_TOOL_CHECK}" != "true" ]]; then
	echo "SKIP: Stalwart is only a dependency of this deploy."
	exit 0
fi

: "${STALWART_MIGRATE_IMAGE:?missing STALWART_MIGRATE_IMAGE}"
: "${STALWART_VERSION:?missing STALWART_VERSION}"
: "${STORE_MIGRATION_SCRIPT:?missing STORE_MIGRATION_SCRIPT}"

WORKDIR="$(mktemp -d)"
cleanup() { rm -rf "${WORKDIR}"; }
trap cleanup EXIT

cp "${STORE_MIGRATION_SCRIPT}" "${WORKDIR}/migrate.sh"
printf 'IMAGE=%q\nTARGET_VERSION=%q\n' "${STALWART_MIGRATE_IMAGE}" "${STALWART_VERSION}" >"${WORKDIR}/migrate.env"
bash "${WORKDIR}/migrate.sh" tool
