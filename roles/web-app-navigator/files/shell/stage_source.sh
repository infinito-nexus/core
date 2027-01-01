#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-navigator/tests/integration/python/tasks/test_pod_source.py
# Param: $1 - the checkout of the core repository
# Param: $2 - the folder that takes the files the presentation reads of it
# Output: CHANGED when the folder got new content
set -eu

source=$1
target=$2
fresh="${target}.new"

rm -rf "${fresh}"
mkdir -p "${fresh}"
cd "${source}"
tar -chf "${fresh}.tar" roles/*/README.md roles/*/meta/main.yml inventories/bundles/*/*/inventory.yml
tar -xf "${fresh}.tar" -C "${fresh}"
rm "${fresh}.tar"

if [ -d "${target}" ] && diff -r "${target}" "${fresh}" >/dev/null; then
	rm -r "${fresh}"
	exit 0
fi
rm -rf "${target}"
mv "${fresh}" "${target}"
echo CHANGED
