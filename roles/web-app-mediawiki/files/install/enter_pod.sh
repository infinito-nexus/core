#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-mediawiki/tests/integration/python/test_pod.py
# Usage: enter_pod.sh USER ADDRESS SCRIPT [ARGUMENT...]
# Param stdin: the password of the database, then the one of the administrator, one per line.
set -euo pipefail

user="$1"
address="$2"
script="$3"
shift 3

mapfile -t given
MW_DB_PASSWORD="${given[0]:?the password of the database arrived empty on stdin}"
MW_ADMIN_PASSWORD="${given[1]:?the password of the administrator arrived empty on stdin}"
export MW_DB_PASSWORD MW_ADMIN_PASSWORD

exec container exec -u "$user" -e MW_DB_PASSWORD -e MW_ADMIN_PASSWORD "$address" \
	bash -c "$script" in_pod.sh "$@"
