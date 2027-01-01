#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_recover.py
# Arguments:
#   $1  the folder the names start in
#   $2  the rights as an octal number
# Input: names of files and folders, each with a NUL at its end
# Output: the checksum of the input
set -eu
# shellcheck disable=SC3040
set -o pipefail

cd "$1"
exec 4>&1
{ tee /dev/fd/3 | sha256sum >&4; } 3>&1 | xargs -0 chmod "$2"
