#!/usr/bin/env bash
# Update runs as a one-shot throwaway container, not `container exec` against
# the live task: under swarm a not-yet-installed task can be reaped by the
# healthcheck mid-update otherwise.
set -euo pipefail

NETWORK="$1"; MARIADB_IMAGE="$2"; MARIADB_VERSION="$3"
DB_HOST="$4"; DB_PORT="$5"; DB_USER="$6"; DB_NAME="$7"
MW_USER="$8"; MW_IMAGE="$9"; MW_VERSION="${10}"; MW_HTML_DIR="${11}"
MW_URL="${12}"; MW_SITENAME="${13}"; ADMIN_NAME="${14}"

{ IFS= read -r MW_DB_PASSWORD && IFS= read -r MW_ADMIN_PASSWORD; } || {
    echo "the database and the admin password must arrive on stdin, one per line" >&2
    exit 1
}
: "${MW_DB_PASSWORD:?the database password must be the first line on stdin}"
: "${MW_ADMIN_PASSWORD:?the admin password must be the second line on stdin}"
export MW_DB_PASSWORD MW_ADMIN_PASSWORD
: "${MW_CUSTOM_IMAGE:?MW_CUSTOM_IMAGE env var required for update}"
: "${MW_LOCALSETTINGS_HOST_PATH:?MW_LOCALSETTINGS_HOST_PATH env var required for update}"
: "${MW_LOCALSETTINGS_CONTAINER_PATH:?MW_LOCALSETTINGS_CONTAINER_PATH env var required for update}"
: "${MW_LOCAL_MOUNT_DIR:?MW_LOCAL_MOUNT_DIR env var required for update}"
: "${MW_LOCAL_PATH:?MW_LOCAL_PATH env var required for update}"
: "${MW_VOLUME_IMAGES:?MW_VOLUME_IMAGES env var required for update}"
: "${MW_VOLUME_EXTENSIONS:?MW_VOLUME_EXTENSIONS env var required for update}"

MW_NETWORK_OBJSTORE="${MW_NETWORK_OBJSTORE:-}"
objstore_network=()
if [ -n "$MW_NETWORK_OBJSTORE" ] && [ "$MW_NETWORK_OBJSTORE" != "$NETWORK" ]; then
    objstore_network=(--network "$MW_NETWORK_OBJSTORE")
fi

table_count="$(CA_CONTAINER_ENABLED=0 MYSQL_PWD="$MW_DB_PASSWORD" container run --rm --network "$NETWORK" -e MYSQL_PWD \
        "${MARIADB_IMAGE}:${MARIADB_VERSION}" \
        mariadb -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" \
                -N -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$DB_NAME';")"
if [[ ! "$table_count" =~ ^[0-9]+$ ]]; then
    echo "[mw] the table count query answered no number: $table_count" >&2
    exit 1
fi

if [ "$table_count" = "0" ]; then
    echo "[mw] Fresh DB detected -> running install (one-shot)"
    # shellcheck disable=SC2016
    container run --rm \
        --network "$NETWORK" \
        -u "$MW_USER" \
        -e MW_DB_PASSWORD \
        -e MW_ADMIN_PASSWORD \
        "$MW_IMAGE:$MW_VERSION" \
        bash -c 'umask 077 && printf "%s" "$MW_DB_PASSWORD" > /tmp/dbpass && printf "%s" "$MW_ADMIN_PASSWORD" > /tmp/pass && exec php "$@" --dbpassfile /tmp/dbpass --passfile /tmp/pass' _ \
            "$MW_HTML_DIR/maintenance/run.php" install \
            --confpath /tmp \
            --dbtype mysql \
            --dbserver "$DB_HOST:$DB_PORT" \
            --dbname "$DB_NAME" \
            --dbuser "$DB_USER" \
            --server "$MW_URL" \
            --scriptpath "" \
            "$MW_SITENAME" \
            "$ADMIN_NAME"
else
    echo "[mw] DB already initialized -> skipping install"
fi

echo "[mw] Running update --quick via one-shot custom-image container"
container run --rm \
    --network "$NETWORK" \
    ${objstore_network[@]+"${objstore_network[@]}"} \
    -u "$MW_USER" \
    -v "${MW_VOLUME_IMAGES}:${MW_HTML_DIR}/images" \
    -v "${MW_VOLUME_EXTENSIONS}:${MW_HTML_DIR}/extensions" \
    -v "${MW_LOCALSETTINGS_HOST_PATH}:${MW_LOCALSETTINGS_CONTAINER_PATH}:ro" \
    -v "${MW_LOCAL_MOUNT_DIR}:${MW_LOCAL_PATH}:ro" \
    "${MW_CUSTOM_IMAGE}" \
    php "${MW_HTML_DIR}/maintenance/run.php" update --quick
