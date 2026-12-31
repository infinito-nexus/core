#!/usr/bin/env bash
# shellcheck shell=bash
# Env (rendered into test.env from templates/test.env.j2):
#   PEERTUBE_CONTAINER         resolved PeerTube container (CLI_LOCAL_CID)
#   PEERTUBE_UPLOAD_CHECK_B64  input of upload_accounts.js, which documents it

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[ -n "${PEERTUBE_CONTAINER}" ] || {
	echo "[FATAL] PEERTUBE_CONTAINER unset; the PeerTube container was not resolved" >&2
	exit 2
}

# nocheck: container-exec-resolver
printf '%s' "${PEERTUBE_UPLOAD_CHECK_B64}" | base64 -d | container exec -i "${PEERTUBE_CONTAINER}" \
	node --input-type=commonjs -e "$(cat "${here}/upload_accounts.js")"
