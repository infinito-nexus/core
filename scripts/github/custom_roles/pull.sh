#!/usr/bin/env bash
# Param:
#   INFINITO_CUSTOM_ROLES_TOKEN       installation token, read by credential.sh
#   INFINITO_CUSTOM_ROLES_INVENTORY   inventory file written by the prepare step
set -euo pipefail

: "${INFINITO_CUSTOM_ROLES_TOKEN:?INFINITO_CUSTOM_ROLES_TOKEN must be set}"                 # nocheck: workflow-injected credential; a registry entry would let the .env generator write it to disk
inventory="${INFINITO_CUSTOM_ROLES_INVENTORY:?INFINITO_CUSTOM_ROLES_INVENTORY must be set}" # nocheck: run-time path the prepare step writes; a static default would name no inventory

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
cd "${REPO_ROOT}"

# shellcheck source=scripts/meta/env/load.sh
source scripts/meta/env/load.sh

trap 'rm -rf -- "$(dirname "${inventory}")"' EXIT

# nocheck: url - a git config key scoping the extraheader to github.com, never fetched
extraheader_key='http.https://github.com/.extraheader'
if [[ "${SCRIPT_DIR}" == *"'"* ]]; then
	echo "[ERROR] the checkout path holds a single quote; git cannot run the credential helper from it" >&2
	exit 1
fi
shell_quoted_helper="!'${SCRIPT_DIR}/credential.sh'"

# Exception: an empty credential.helper drops every helper the runner configured, and an
# empty extraheader drops the GITHUB_TOKEN header actions/checkout persisted,
# which would otherwise answer for github.com before the App token.
GIT_CONFIG_COUNT=3 \
	GIT_CONFIG_KEY_0=credential.helper \
	GIT_CONFIG_VALUE_0='' \
	GIT_CONFIG_KEY_1=credential.https://github.com.helper \
	GIT_CONFIG_VALUE_1="${shell_quoted_helper}" \
	GIT_CONFIG_KEY_2="${extraheader_key}" \
	GIT_CONFIG_VALUE_2='' \
	"${PYTHON}" -m cli.meta.ci.custom_roles pull --inventory "${inventory}"
