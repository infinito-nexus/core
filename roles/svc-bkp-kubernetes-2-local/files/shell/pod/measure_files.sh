#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_script.py
# Arguments:
#   $1  the folder
# Output: how many KiB its content takes
set -eu

du -skx "$1"
