#!/usr/bin/env bash
# shellcheck shell=bash
#
# Env (rendered into test.env from templates/test.env.j2):
#   PIPER_CONTAINER   resolved container of piper's server (CLI_LOCAL_CID)
#   SPEECH_MODE       deployment mode; kubernetes also restarts the services, see restart.sh
#   and every variable the docstrings of probe.py and restart.sh name

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

: "${PIPER_CONTAINER:?the container of the piper server was not resolved}"

# nocheck: container-exec-resolver  address resolved by the caller and passed in
container exec -i \
	-e "CLI_DEADLINE=${CLI_DEADLINE}" \
	-e "PIPER_HEALTH_PATH=${PIPER_HEALTH_PATH}" \
	-e "PIPER_INFERENCE_PATH=${PIPER_INFERENCE_PATH}" \
	-e "PIPER_PORT=${PIPER_PORT}" \
	-e "PIPER_TIMEOUT=${PIPER_TIMEOUT}" \
	-e "SPEECH_HEALTH_PATH=${SPEECH_HEALTH_PATH}" \
	-e "SPEECH_INFERENCE_PATH=${SPEECH_INFERENCE_PATH}" \
	-e "SPEECH_TIMEOUT=${SPEECH_TIMEOUT}" \
	-e "SPEECH_URL=${SPEECH_URL}" \
	"${PIPER_CONTAINER}" python3 - <"${here}/probe.py"

if [ "${SPEECH_MODE}" = "kubernetes" ]; then
	bash "${here}/restart.sh"
fi
