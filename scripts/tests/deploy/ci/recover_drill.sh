#!/usr/bin/env bash
# Compose-side full-recovery verification. Runs inside the single-host compose
# deploy container, where every recovery target is local -> `recover full`
# fits. Seeds a backup root (nfs + secrets, plus a docker volume when the
# container has an inner docker daemon), then `recover full <root> localhost`
# restores every seeded type into its live target and the markers are
# verified. Non-stack role deploys carry no inner dockerd; they still drill
# the nfs + secrets legs because the full planner only recovers repos that
# exist under the backup root.
#
# Verifies the `full` orchestrator + discovery + the per-type recover.py end to
# end. The backup tree is seeded (not produced by a real backup run -- the
# multi-node swarm DR drill covers the real backup->recover chain).
#
# Destructive: nfs/secrets recover with `rsync --delete` into the live system
# paths, so this must be the last step before teardown and only ever inside
# the disposable CI container -- never on a host whose state matters.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"
DIR_SECRETS="$(PYTHONPATH="${REPO}" python3 -c 'from utils.paths import DIR_SECRETS; print(DIR_SECRETS)')"
NFS_BASE="$(PYTHONPATH="${REPO}" python3 -c 'from cli.administration.recover.paths import NFS_EXPORT_BASE; print(NFS_EXPORT_BASE)')"
NFS_STATE_SUBDIR="$(PYTHONPATH="${REPO}" python3 -c 'from utils.storage.nfs import STATE_SUBDIR; print(STATE_SUBDIR)')"
VOL="recoverdrill_data"
NFS_VOL_REL="${NFS_STATE_SUBDIR}/${VOL}"
TOKEN="compose-recover-drill"
MARKER=".recoverdrill-marker"
ROOT="/tmp/recoverdrill-backup"
GEN="20260101000000"
NFS_FILES="${ROOT}/HASH/backup-nfs-to-local/${GEN}/files"
SEC_FILES="${ROOT}/HASH/backup-secrets-to-local/${GEN}/files/secrets"
VOL_FILES="${ROOT}/HASH/backup-docker-to-local/${GEN}/${VOL}/files"

if ! command -v rsync >/dev/null; then
	echo "SKIP recover drill: rsync not available in this image"
	exit 0
fi

HAVE_DOCKER=1
if ! docker info >/dev/null 2>&1; then
	HAVE_DOCKER=0
	echo "NOTE recover drill: no docker daemon (non-stack role deploy) -> volume leg skipped, nfs+secrets still drilled"
fi

echo "==> [1/3] seed backup root"
rm -rf "${ROOT}"
mkdir -p "${NFS_FILES}/${NFS_VOL_REL}" "${SEC_FILES}" "${NFS_BASE}" "${DIR_SECRETS}"
printf '%s' "${TOKEN}" >"${NFS_FILES}/${NFS_VOL_REL}/${MARKER}"
printf '%s' "${TOKEN}" >"${SEC_FILES}/${MARKER}"
if [ "${HAVE_DOCKER}" = "1" ]; then
	mkdir -p "${VOL_FILES}"
	printf '%s' "${TOKEN}" >"${VOL_FILES}/${MARKER}"
	docker volume rm -f "${VOL}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	docker volume create "${VOL}" >/dev/null
	# Exception: `recover full` fails on a database volume of this host the generation lacks, so the seeded generation holds each one as an empty dump dir.
	PYTHONPATH="${REPO}" python3 - "$(dirname "${VOL_FILES}")/.." <<'PY'
import sys
from pathlib import Path

from utils.recovery.databases import unheld_volumes

generation = Path(sys.argv[1]).resolve()
for volume in unheld_volumes(generation):
    (generation / volume / "sql").mkdir(parents=True)
PY
fi

echo "==> [2/3] recover full ${ROOT} localhost (the full planner recovers every seeded repo)"
PYTHONPATH="${REPO}" python3 -m cli.administration.recover \
	full "${ROOT}" localhost --no-safety-backup

echo "==> [3/3] verify restored markers"
grep -qF "${TOKEN}" "${NFS_BASE}/${NFS_VOL_REL}/${MARKER}"
echo "    OK nfs marker restored to ${NFS_BASE}/${NFS_VOL_REL}"
grep -qF "${TOKEN}" "${DIR_SECRETS}/${MARKER}"
echo "    OK secrets marker restored to ${DIR_SECRETS}"
if [ "${HAVE_DOCKER}" = "1" ]; then
	grep -qF "${TOKEN}" "/var/lib/docker/volumes/${VOL}/_data/${MARKER}"
	echo "    OK volume marker restored to docker volume ${VOL}"
	docker volume rm -f "${VOL}" >/dev/null 2>&1 || true # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
	echo "==> compose recover drill PASSED (full: nfs -> volume -> secrets)"
else
	echo "==> compose recover drill PASSED (nfs -> secrets; volume leg skipped without docker)"
fi
