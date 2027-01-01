#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/test_receive_files.py
# Arguments:
#   $1  the folder whose content is replaced
# Input: a tar stream
# Output: its checksum
set -eu
# shellcheck disable=SC3040
set -o pipefail

umask 077
cd "$1"
find . -mindepth 1 -type d ! -perm -700 -exec chmod u+rwx {} \;
find . -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf -- {} +
exec 4>&1
{ tee /dev/fd/3 | sha256sum >&4; } 3>&1 | { tar -xof - && cat >/dev/null; }
