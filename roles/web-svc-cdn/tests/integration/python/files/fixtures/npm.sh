#!/usr/bin/env bash
# Param: PWD            folder with the manifests, named like the role
# Param: STUB_PACKAGES folder with one <role>/node_modules per role
# Param: STUB_FAIL      role whose install fails, empty when all work
set -eu
[ -f package.json ]
[ -f package-lock.json ]
role="${PWD##*/}"
[ "${role}" != "${STUB_FAIL?}" ]
cp -R "${STUB_PACKAGES:?}/${role}/node_modules" .
