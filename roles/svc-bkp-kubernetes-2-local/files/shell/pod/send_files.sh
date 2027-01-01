#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_script.py
# Arguments:
#   $1  the folder
# Output: its content as a tar stream, and on stderr the checksum of the stream
set -eu
# shellcheck disable=SC3040
set -o pipefail

cd "$1"
exec 4>&1
{ tar -cf - --exclude ./lost+found . | tee /dev/fd/3 >&4; } 3>&1 | sha256sum >&2
