#!/usr/bin/env bash
# Param: WEBMAIL_CONTAINER   - name of the Roundcube container this deploy replaces
# Param: WEBMAIL_DB_FILE     - Roundcube's SQLite database, as a path inside that container
# Param: WEBMAIL_DB_VOLUME   - docker volume the new container mounts at the database's directory
# Param: WEBMAIL_PROJECT     - compose project the volume belongs to
# Param: WEBMAIL_VOLUME_KEY  - key of the volume in compose.yml
# Output: one SKIPPED, KEPT or COPIED line; COPIED means the volume changed and the old container is stopped.
set -Eeuo pipefail

: "${WEBMAIL_CONTAINER:?}"
: "${WEBMAIL_DB_FILE:?}"
: "${WEBMAIL_DB_VOLUME:?}"
: "${WEBMAIL_PROJECT:?}"
: "${WEBMAIL_VOLUME_KEY:?}"

database_dir="$(dirname -- "$WEBMAIL_DB_FILE")"
database="$(basename -- "$WEBMAIL_DB_FILE")"

container_listed="$(container container ls -aq -f "name=^${WEBMAIL_CONTAINER}$")"
if [ -z "$container_listed" ]; then
	echo "SKIPPED: no container ${WEBMAIL_CONTAINER} on this host"
	exit 0
fi

mounted="$(container inspect --type container --format '{{ range .Mounts }}{{ println .Destination }}{{ end }}' "$WEBMAIL_CONTAINER")"
if grep -qxF -- "$database_dir" <<<"$mounted"; then
	echo "KEPT: ${WEBMAIL_CONTAINER} already serves ${database_dir} from a volume"
	exit 0
fi

written="$(container container diff "$WEBMAIL_CONTAINER")"
if ! grep -qxF -- "A ${WEBMAIL_DB_FILE}" <<<"$written"; then
	echo "SKIPPED: ${WEBMAIL_CONTAINER} never wrote ${WEBMAIL_DB_FILE}"
	exit 0
fi

volume_listed="$(container volume ls -q -f "name=^${WEBMAIL_DB_VOLUME}$")"
if [ -z "$volume_listed" ]; then
	container volume create \
		--label "com.docker.compose.project=${WEBMAIL_PROJECT}" \
		--label "com.docker.compose.volume=${WEBMAIL_VOLUME_KEY}" \
		"$WEBMAIL_DB_VOLUME" >/dev/null
fi
root="$(container volume inspect --format '{{ .Mountpoint }}' "$WEBMAIL_DB_VOLUME")"

running="$(container inspect --type container --format '{{ .State.Running }}' "$WEBMAIL_CONTAINER")"
staging="$(mktemp -d -- "${root}/incoming.XXXXXX")"

bring_back() {
	echo "FAILED: ${WEBMAIL_DB_FILE} was not carried over; ${WEBMAIL_CONTAINER} still holds it and was not replaced" >&2
	rm -rf -- "$staging"
	if [ "$running" = "true" ]; then
		container container start "$WEBMAIL_CONTAINER" >/dev/null
	fi
}
trap bring_back ERR

container container stop "$WEBMAIL_CONTAINER" >/dev/null
# nocheck: container-cp - runs in compose mode only, on the node that holds the container
container container cp -a "${WEBMAIL_CONTAINER}:${database_dir}/." "$staging"

set_aside=""
earlier=(-mindepth 1 -maxdepth 1 ! -name "$(basename -- "$staging")" ! -name 'replaced.*')
found="$(find "$root" "${earlier[@]}" -print -quit)"
if [ -n "$found" ]; then
	replaced="$(mktemp -d -- "${root}/replaced.XXXXXX")"
	find "$root" "${earlier[@]}" -exec mv -t "$replaced" -- {} +
	set_aside="; an earlier copy is set aside in ${replaced}, look there when address books are missing"
fi

find "$staging" -mindepth 1 -maxdepth 1 ! -name "$database" -exec mv -t "$root" -- {} +
mv -- "${staging}/${database}" "${root}/${database}"
rmdir -- "$staging"
sync --file-system "$root"
echo "COPIED: ${WEBMAIL_DB_FILE} to ${WEBMAIL_DB_VOLUME}${set_aside}"
