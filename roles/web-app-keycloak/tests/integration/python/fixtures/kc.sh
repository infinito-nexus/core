#!/bin/sh
# Env: IMAGE the folder that stands for the root of the image.
set -eu
home="$IMAGE/opt/keycloak"
: >"$IMAGE/tmp/zip-builder-files"
echo "built for $KC_DB" >"$home/lib/quarkus/transformed-bytecode.jar"
mkdir "$home/data/transaction-logs"
echo "$KEYCLOAK_PERMANENT_ADMIN_USERNAME" >"$home/.keycloak/kcadm.config"
exec cat "$home/lib/quarkus/quarkus-application.dat" "$home/lib/quarkus/transformed-bytecode.jar"
