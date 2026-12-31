#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/sys-svc-compose/tests/integration/python/files/test_fill_volumes.py
# Param: 1 - the image of the pod
# Param: 2 - the volumes it shares with the pods of other services
# Param: 3... - the command that takes the lock of each volume
set -eu
if ! command -v flock >/dev/null; then
	echo "the image $1 holds no program flock, and without it a pod cannot share the volume $2 with the pod of another service" >&2
	exit 1
fi
shift 2
exec "$@"
